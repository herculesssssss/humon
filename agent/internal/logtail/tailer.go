package logtail

import (
	"bufio"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

const (
	maxStackBytes = 16000
	maxStackLines = 200
)

// LogEntry 对应服务端 /api/ingest/logs 的单条结构化日志。
type LogEntry struct {
	Timestamp  string `json:"timestamp"`
	Level      string `json:"level"`
	Logger     string `json:"logger"`
	Source     string `json:"source"`
	Message    string `json:"message"`
	StackTrace string `json:"stack_trace"`
}

// LogPayload 为批量推送到 /api/ingest/logs 的数据包。
type LogPayload struct {
	AssetKey  string            `json:"asset_key"`
	Name      string            `json:"name"`
	Env       string            `json:"env"`
	Category  string            `json:"category"`
	AssetType string            `json:"asset_type"`
	Target    string            `json:"target"`
	Labels    map[string]string `json:"labels"`
	Entries   []LogEntry        `json:"entries"`
}

// 匹配常见 Java / Spring Boot / Logback / Log4j2 / Tomcat 日志时间戳首行。
var (
	tsPrefixRe = regexp.MustCompile(`^\[?(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?(?:Z|[+-]\d{2}:?\d{2})?)\]?\s+(.*)$`)
	levelRe    = regexp.MustCompile(`(?i)^\[?(ERROR|FATAL|SEVERE|WARN|WARNING|INFO|DEBUG|TRACE)\]?\b[\s:\-]*(.*)$`)
	springRe   = regexp.MustCompile(`^\d+\s+---\s+\[[^\]]+\]\s+([^\s:]+)\s*:\s*(.*)$`)
	bracketRe  = regexp.MustCompile(`^\[[^\]]+\]\s+([^\s:\-]+)\s*[:\-]\s*(.*)$`)
)

func normalizeLevel(raw string) string {
	switch strings.ToUpper(strings.TrimSpace(raw)) {
	case "ERROR", "FATAL", "SEVERE":
		return "ERROR"
	case "WARN", "WARNING":
		return "WARN"
	case "DEBUG", "TRACE":
		return "DEBUG"
	default:
		return "INFO"
	}
}

func levelRank(level string) int {
	switch normalizeLevel(level) {
	case "ERROR":
		return 3
	case "WARN":
		return 2
	case "INFO":
		return 1
	default:
		return 0
	}
}

func parseTimestamp(raw string) time.Time {
	normalized := strings.Replace(strings.TrimSpace(raw), ",", ".", 1)
	layouts := []string{
		time.RFC3339Nano,
		time.RFC3339,
		"2006-01-02 15:04:05.000000",
		"2006-01-02 15:04:05.000",
		"2006-01-02 15:04:05",
		"2006-01-02T15:04:05.000",
		"2006-01-02T15:04:05",
	}
	for _, layout := range layouts {
		if t, err := time.ParseInLocation(layout, normalized, time.Local); err == nil {
			return t.UTC()
		}
	}
	return time.Now().UTC()
}

// ParseLine 解析单行日志，返回是否为新日志首行以及结构化字段。
func ParseLine(line, source string) (bool, LogEntry) {
	trimmed := strings.TrimRight(line, "\r\n")
	match := tsPrefixRe.FindStringSubmatch(trimmed)
	if match == nil {
		return false, LogEntry{}
	}

	ts := parseTimestamp(match[1])
	rest := strings.TrimSpace(match[2])
	level := "INFO"
	logger := ""
	msg := rest

	if lm := levelRe.FindStringSubmatch(rest); lm != nil {
		level = normalizeLevel(lm[1])
		rest = strings.TrimSpace(lm[2])
		msg = rest
	}

	if sm := springRe.FindStringSubmatch(rest); sm != nil {
		logger = sm[1]
		msg = strings.TrimSpace(sm[2])
	} else if bm := bracketRe.FindStringSubmatch(rest); bm != nil {
		logger = bm[1]
		msg = strings.TrimSpace(bm[2])
	}

	if msg == "" {
		msg = trimmed
	}

	return true, LogEntry{
		Timestamp: ts.Format(time.RFC3339Nano),
		Level:     level,
		Logger:    logger,
		Source:    source,
		Message:   msg,
	}
}

// FileTailer 追踪单个本地日志文件，支持 logrotate 轮转、截断检测、重启位点续读与 Java 多行异常堆栈合并。
type FileTailer struct {
	assetKey      string
	filePath      string
	sourceName    string
	fromBeginning bool
	minLevelRank  int
	flushAfter    time.Duration

	hasSavedCP  bool
	savedCP     FileCheckpoint
	file        *os.File
	fileInfo    os.FileInfo
	offset      int64
	initialized bool
	partialLine string

	pending      *LogEntry
	pendingLines int
	pendingAt    time.Time
}

func NewFileTailer(assetKey, filePath string, fromBeginning bool) *FileTailer {
	return &FileTailer{
		assetKey:      assetKey,
		filePath:      filePath,
		sourceName:    filepath.Base(filePath),
		fromBeginning: fromBeginning,
		minLevelRank:  0,
		flushAfter:    1 * time.Second,
	}
}

func (t *FileTailer) SetMinLevel(level string) {
	raw := strings.ToUpper(strings.TrimSpace(level))
	if raw == "" || raw == "ALL" || raw == "DEBUG" || raw == "TRACE" {
		t.minLevelRank = 0
		return
	}
	t.minLevelRank = levelRank(raw)
}

func (t *FileTailer) SetCheckpoint(cp FileCheckpoint) {
	t.savedCP = cp
	t.hasSavedCP = true
}

func (t *FileTailer) Checkpoint() (FileCheckpoint, bool) {
	if !t.initialized {
		return FileCheckpoint{}, false
	}
	return FileCheckpoint{
		Inode:  fileInode(t.fileInfo),
		Offset: t.offset,
	}, true
}

func (t *FileTailer) shouldEmit(entry LogEntry) bool {
	return levelRank(entry.Level) >= t.minLevelRank
}

func (t *FileTailer) AssetKey() string { return t.assetKey }
func (t *FileTailer) FilePath() string { return t.filePath }

func (t *FileTailer) Close() {
	if t.file != nil {
		_ = t.file.Close()
		t.file = nil
	}
}

func (t *FileTailer) ensureOpen() error {
	stat, err := os.Stat(t.filePath)
	if err != nil {
		return err
	}

	if t.file != nil {
		// 检查是否发生 logrotate 轮转或 copytruncate 截断
		if t.fileInfo != nil && !os.SameFile(t.fileInfo, stat) {
			_ = t.file.Close()
			t.file = nil
			t.offset = 0
			t.partialLine = ""
		} else if stat.Size() < t.offset {
			if _, seekErr := t.file.Seek(0, io.SeekStart); seekErr == nil {
				t.offset = 0
				t.partialLine = ""
			}
		} else {
			return nil
		}
	}

	f, err := os.Open(t.filePath)
	if err != nil {
		return err
	}
	if !t.initialized {
		curInode := fileInode(stat)
		if t.hasSavedCP && t.savedCP.Offset >= 0 {
			// 重启续读：同一 inode 且未截断则精准回到上次字节偏移；若已轮转或截断则从 0 续读防止漏日志
			if (t.savedCP.Inode == 0 || curInode == 0 || t.savedCP.Inode == curInode) && t.savedCP.Offset <= stat.Size() {
				if pos, seekErr := f.Seek(t.savedCP.Offset, io.SeekStart); seekErr == nil {
					t.offset = pos
				}
			} else {
				t.offset = 0
			}
		} else if !t.fromBeginning {
			// 首次启动默认从文件末尾开始 tail，避免把几个 GB 历史旧日志一次性灌进服务端
			if endPos, seekErr := f.Seek(0, io.SeekEnd); seekErr == nil {
				t.offset = endPos
			}
		} else {
			t.offset = 0
		}
	} else {
		t.offset = 0
	}
	t.initialized = true
	t.file = f
	t.fileInfo = stat
	return nil
}

func (t *FileTailer) appendStackLine(line string, now time.Time) {
	if t.pending == nil {
		return
	}
	if t.pendingLines >= maxStackLines || len(t.pending.StackTrace) >= maxStackBytes {
		return
	}
	if t.pending.StackTrace == "" {
		t.pending.StackTrace = line
	} else {
		t.pending.StackTrace += "\n" + line
	}
	t.pendingLines++
	t.pendingAt = now
}

// Poll 读取当前文件新增行并输出已合并完成的日志事件（支持跨多行合并 Java 异常堆栈）。
func (t *FileTailer) Poll(now time.Time) []LogEntry {
	var ready []LogEntry

	if err := t.ensureOpen(); err == nil && t.file != nil {
		reader := bufio.NewReaderSize(t.file, 64*1024)
		for {
			chunk, readErr := reader.ReadString('\n')
			if len(chunk) > 0 {
				t.offset += int64(len(chunk))
				if !strings.HasSuffix(chunk, "\n") {
					// 半行尚未写完，缓存待下一轮拼齐
					t.partialLine += chunk
					break
				}
				fullLine := t.partialLine + chunk
				t.partialLine = ""
				trimmed := strings.TrimRight(fullLine, "\r\n")
				if strings.TrimSpace(trimmed) == "" {
					continue
				}

				isStart, entry := ParseLine(trimmed, t.sourceName)
				if isStart {
					if t.pending != nil {
						if t.shouldEmit(*t.pending) {
							ready = append(ready, *t.pending)
						}
					}
					copied := entry
					t.pending = &copied
					t.pendingLines = 0
					t.pendingAt = now
				} else if t.pending != nil {
					// 非时间戳行（如 java.lang.* / \tat ... / Caused by:）并入上一条日志堆栈
					t.appendStackLine(trimmed, now)
				} else {
					// 孤立无时间戳行兜底为普通 INFO 日志
					t.pending = &LogEntry{
						Timestamp: now.UTC().Format(time.RFC3339Nano),
						Level:     "INFO",
						Source:    t.sourceName,
						Message:   trimmed,
					}
					t.pendingLines = 0
					t.pendingAt = now
				}
			}
			if readErr != nil {
				break
			}
		}
	}

	// 若当前缓存条超过 flushAfter 没有新堆栈行追加，则立即落袋推送（防最后一条异常卡住）
	if t.pending != nil && now.Sub(t.pendingAt) >= t.flushAfter {
		if t.shouldEmit(*t.pending) {
			ready = append(ready, *t.pending)
		}
		t.pending = nil
		t.pendingLines = 0
	}

	return ready
}

// Flush 强制输出尚未落袋的最后一条缓存日志（用于进程退出或 --once 模式）。
func (t *FileTailer) Flush() []LogEntry {
	if t.pending == nil {
		return nil
	}
	var out []LogEntry
	if t.shouldEmit(*t.pending) {
		out = []LogEntry{*t.pending}
	}
	t.pending = nil
	t.pendingLines = 0
	return out
}
