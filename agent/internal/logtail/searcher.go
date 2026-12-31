package logtail

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"
)

const (
	defaultSearchLimit      = 200
	maxSearchLimit          = 500
	maxSearchContextLines   = 20
	defaultSearchMaxSeconds = 15
	maxSearchMaxSeconds     = 25
	maxSearchPayloadBytes   = 1400 * 1024
	maxSearchMessageBytes   = 4000
	maxSearchContextBytes   = 600
	reverseBlockBytes       = 4 * 1024 * 1024
	binarySearchStopWindow  = 64 * 1024
	binarySearchMarginBytes = 128 * 1024
	maxProbeBytes           = 1024 * 1024
)

func truncateUTF8(s string, maxBytes int) string {
	if len(s) <= maxBytes {
		return s
	}
	cut := maxBytes
	for cut > 0 && !utf8.ValidString(s[:cut]) {
		cut--
	}
	return s[:cut] + " ...[truncated]"
}

// enforceJSONPayloadBudget 确保最终序列化后的 JSON 严格低于服务端上报上限，避免触发 HTTP 413。
func enforceJSONPayloadBudget(res *SearchResult, budgetBytes int, isDesc bool) {
	if len(res.Entries) <= 1 {
		return
	}
	raw, err := json.Marshal(res)
	if err != nil || len(raw) <= budgetBytes {
		return
	}

	// 二分查找可安全装入 budgetBytes 的最大前缀条数
	lo, hi := 1, len(res.Entries)
	best := 1
	for lo <= hi {
		mid := lo + (hi-lo)/2
		probe := *res
		probe.Entries = res.Entries[:mid]
		probe.TotalMatched = mid
		b, mErr := json.Marshal(&probe)
		if mErr == nil && len(b) <= budgetBytes {
			best = mid
			lo = mid + 1
		} else {
			hi = mid - 1
		}
	}

	if best < len(res.Entries) {
		droppedFirst := res.Entries[best]
		lastKept := res.Entries[best-1]
		res.Entries = res.Entries[:best]
		res.TotalMatched = best
		res.Truncated = true
		res.TruncatedReason = "size_limit"
		res.Completed = false
		if isDesc {
			if lastKept.ByteOffset > 0 {
				res.NextOffset = lastKept.ByteOffset
			}
		} else if droppedFirst.ByteOffset > 0 {
			res.NextOffset = droppedFirst.ByteOffset
		}
	}
}

// SearchRequest 描述从服务端下发的结构化日志文件全文检索参数（支持单日/跨天区间、正倒序与分片游标续扫）。
type SearchRequest struct {
	AssetKey        string `json:"asset_key"`
	Date            string `json:"date"`              // 起始日期 YYYY-MM-DD（可选）
	EndDate         string `json:"end_date"`          // 结束日期 YYYY-MM-DD（可选，空则同 Date）
	StartTime       string `json:"start_time"`        // HH:MM 或 HH:MM:SS（可选）
	EndTime         string `json:"end_time"`          // HH:MM 或 HH:MM:SS（可选）
	Level           string `json:"level"`             // all / ERROR / WARN / INFO / DEBUG
	Keyword         string `json:"keyword"`           // 关键字或正则
	IsRegex         bool   `json:"is_regex"`          // 是否按正则匹配
	CaseSensitive   bool   `json:"case_sensitive"`    // 是否区分大小写
	ContextLines    int    `json:"context_lines"`     // 命中前后附带上下文行数（0~20）
	Limit           int    `json:"limit"`             // 本次分片最多返回条数（1~500）
	MaxSeconds      int    `json:"max_seconds"`       // 单片最大扫描耗时秒数（3~25，默认 15s 防网关 60s 超时）
	Order           string `json:"order"`             // desc（最新优先，默认）| asc（最早优先）
	StartOffset     int64  `json:"start_offset"`      // 续扫游标（asc 为起始下界，desc 为倒序上界）
	ScanStartOffset int64  `json:"scan_start_offset"` // 续扫固定下界（沿用首片二分定位结果）
	ScanEndOffset   int64  `json:"scan_end_offset"`   // 续扫固定上界（沿用首片二分定位结果）
}

// SearchMatch 表示单条命中的日志记录（含多行堆栈与可选上下文）。
type SearchMatch struct {
	Timestamp     string   `json:"logged_at"`
	Level         string   `json:"level"`
	Logger        string   `json:"logger"`
	Source        string   `json:"source"`
	Message       string   `json:"message"`
	StackTrace    string   `json:"stack_trace"`
	StackLines    int      `json:"stack_lines"`
	ByteOffset    int64    `json:"byte_offset"`
	ContextBefore []string `json:"context_before,omitempty"`
	ContextAfter  []string `json:"context_after,omitempty"`
}

// SearchResult 为全文检索回传给服务端的结构化结果（含分片续扫游标）。
type SearchResult struct {
	SourceFile      string        `json:"source_file"`
	FileSizeBytes   int64         `json:"file_size_bytes"`
	ScanStartOffset int64         `json:"scan_start_offset"`
	ScanEndOffset   int64         `json:"scan_end_offset"`
	NextOffset      int64         `json:"next_offset"`
	Completed       bool          `json:"completed"`
	ScannedBytes    int64         `json:"scanned_bytes"`
	SeekUsed        bool          `json:"seek_used"`
	DurationMs      int64         `json:"duration_ms"`
	TotalMatched    int           `json:"total_matched"`
	Truncated       bool          `json:"truncated"`
	TruncatedReason string        `json:"truncated_reason"`
	CommandPreview  string        `json:"command_preview"`
	Entries         []SearchMatch `json:"entries"`
	Error           string        `json:"error,omitempty"`
}

func normalizeTimePart(raw string, isEnd bool) (string, error) {
	s := strings.TrimSpace(raw)
	if s == "" {
		if isEnd {
			return "23:59:59", nil
		}
		return "00:00:00", nil
	}
	if len(s) == 5 && s[2] == ':' {
		if isEnd {
			s += ":59"
		} else {
			s += ":00"
		}
	}
	if _, err := time.Parse("15:04:05", s); err != nil {
		return "", fmt.Errorf("invalid time format %q (expected HH:MM or HH:MM:SS)", raw)
	}
	return s, nil
}

func resolveSearchWindow(req SearchRequest) (startTS, endTS time.Time, hasStart, hasEnd bool, err error) {
	dateStr := strings.TrimSpace(req.Date)
	endDateStr := strings.TrimSpace(req.EndDate)
	startStr := strings.TrimSpace(req.StartTime)
	endStr := strings.TrimSpace(req.EndTime)

	if dateStr == "" && endDateStr == "" && startStr == "" && endStr == "" {
		return time.Time{}, time.Time{}, false, false, nil
	}
	if dateStr == "" && endDateStr != "" {
		dateStr = endDateStr
	}
	if dateStr == "" {
		dateStr = time.Now().In(time.Local).Format("2006-01-02")
	}
	if endDateStr == "" {
		endDateStr = dateStr
	}
	if _, err := time.ParseInLocation("2006-01-02", dateStr, time.Local); err != nil {
		return time.Time{}, time.Time{}, false, false, fmt.Errorf("invalid date %q (expected YYYY-MM-DD)", dateStr)
	}
	if _, err := time.ParseInLocation("2006-01-02", endDateStr, time.Local); err != nil {
		return time.Time{}, time.Time{}, false, false, fmt.Errorf("invalid end_date %q (expected YYYY-MM-DD)", endDateStr)
	}
	if endDateStr < dateStr {
		return time.Time{}, time.Time{}, false, false, errors.New("end_date must be greater than or equal to date")
	}

	normStart, err := normalizeTimePart(startStr, false)
	if err != nil {
		return time.Time{}, time.Time{}, false, false, err
	}
	normEnd, err := normalizeTimePart(endStr, true)
	if err != nil {
		return time.Time{}, time.Time{}, false, false, err
	}

	sTS, err := time.ParseInLocation("2006-01-02 15:04:05", dateStr+" "+normStart, time.Local)
	if err != nil {
		return time.Time{}, time.Time{}, false, false, err
	}
	eTS, err := time.ParseInLocation("2006-01-02 15:04:05", endDateStr+" "+normEnd, time.Local)
	if err != nil {
		return time.Time{}, time.Time{}, false, false, err
	}
	eTS = eTS.Add(999999999 * time.Nanosecond)
	if eTS.Before(sTS) {
		return time.Time{}, time.Time{}, false, false, errors.New("end_time must be greater than or equal to start_time")
	}
	return sTS.UTC(), eTS.UTC(), true, true, nil
}

// BuildEquivalentCommand 生成等价只读 Linux 查询命令预览（仅用于界面展示，实际由 Go 原生流式引擎执行）。
func BuildEquivalentCommand(filePath string, req SearchRequest) string {
	safePath := shellSingleQuote(filePath)
	parts := make([]string, 0, 4)

	dateStr := strings.TrimSpace(req.Date)
	endDateStr := strings.TrimSpace(req.EndDate)
	startStr := strings.TrimSpace(req.StartTime)
	endStr := strings.TrimSpace(req.EndTime)
	if dateStr != "" || endDateStr != "" || startStr != "" || endStr != "" {
		if dateStr == "" && endDateStr != "" {
			dateStr = endDateStr
		}
		if dateStr == "" {
			dateStr = time.Now().In(time.Local).Format("2006-01-02")
		}
		if endDateStr == "" {
			endDateStr = dateStr
		}
		ns, _ := normalizeTimePart(startStr, false)
		ne, _ := normalizeTimePart(endStr, true)
		parts = append(parts, fmt.Sprintf("awk '$0 >= \"%s %s\" && $0 <= \"%s %s.999\"' %s", dateStr, ns, endDateStr, ne, safePath))
	}

	level := strings.ToUpper(strings.TrimSpace(req.Level))
	if level != "" && level != "ALL" {
		if len(parts) == 0 {
			parts = append(parts, fmt.Sprintf("grep -E %s %s", shellSingleQuote(`\b`+level+`\b`), safePath))
		} else {
			parts = append(parts, fmt.Sprintf("grep -E %s", shellSingleQuote(`\b`+level+`\b`)))
		}
	}

	kw := strings.TrimSpace(req.Keyword)
	if kw != "" {
		flags := "-"
		if !req.CaseSensitive {
			flags += "i"
		}
		if req.IsRegex {
			flags += "E"
		} else {
			flags += "F"
		}
		if req.ContextLines > 0 {
			flags += fmt.Sprintf(" -C %d", clampInt(req.ContextLines, 0, maxSearchContextLines))
		}
		if len(parts) == 0 {
			parts = append(parts, fmt.Sprintf("grep %s %s %s", flags, shellSingleQuote(kw), safePath))
		} else {
			parts = append(parts, fmt.Sprintf("grep %s %s", flags, shellSingleQuote(kw)))
		}
	}

	if len(parts) == 0 {
		if strings.EqualFold(strings.TrimSpace(req.Order), "asc") {
			parts = append(parts, fmt.Sprintf("head -n %d %s", clampInt(req.Limit, 1, maxSearchLimit), safePath))
		} else {
			parts = append(parts, fmt.Sprintf("tail -n %d %s | tac", clampInt(req.Limit, 1, maxSearchLimit), safePath))
		}
	} else {
		limit := req.Limit
		if limit <= 0 {
			limit = defaultSearchLimit
		}
		if strings.EqualFold(strings.TrimSpace(req.Order), "asc") {
			parts = append(parts, fmt.Sprintf("head -n %d", clampInt(limit, 1, maxSearchLimit)))
		} else {
			parts = append(parts, fmt.Sprintf("tail -n %d | tac", clampInt(limit, 1, maxSearchLimit)))
		}
	}
	return strings.Join(parts, " | ")
}

func shellSingleQuote(s string) string {
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}

func clampInt(v, minV, maxV int) int {
	if v < minV {
		return minV
	}
	if v > maxV {
		return maxV
	}
	return v
}

func parse2Digits(s string, i int) (int, bool) {
	a, b := s[i]-'0', s[i+1]-'0'
	if a > 9 || b > 9 {
		return 0, false
	}
	return int(a)*10 + int(b), true
}

func parse4Digits(s string, i int) (int, bool) {
	hi, ok1 := parse2Digits(s, i)
	lo, ok2 := parse2Digits(s, i+2)
	if !ok1 || !ok2 {
		return 0, false
	}
	return hi*100 + lo, true
}

// fastExtractTimestamp 纯字节快速解析常见 YYYY-MM-DD HH:MM:SS[.SSS] 时间戳（零正则分配），遇到显式时区后缀时回退正则解析。
func fastExtractTimestamp(line string) (time.Time, bool) {
	s := line
	hasBracket := false
	if len(s) > 0 && s[0] == '[' {
		hasBracket = true
		s = s[1:]
	}
	if len(s) < 20 {
		return time.Time{}, false
	}
	if s[4] != '-' || s[7] != '-' || (s[10] != ' ' && s[10] != 'T') || s[13] != ':' || s[16] != ':' {
		return time.Time{}, false
	}

	year, okY := parse4Digits(s, 0)
	month, okM := parse2Digits(s, 5)
	day, okD := parse2Digits(s, 8)
	hour, okH := parse2Digits(s, 11)
	minute, okMin := parse2Digits(s, 14)
	sec, okS := parse2Digits(s, 17)
	if !okY || !okM || !okD || !okH || !okMin || !okS {
		return time.Time{}, false
	}
	if month < 1 || month > 12 || day < 1 || day > 31 || hour > 23 || minute > 59 || sec > 59 {
		return time.Time{}, false
	}

	idx := 19
	nsec := 0
	if idx < len(s) && (s[idx] == '.' || s[idx] == ',') {
		idx++
		mult := 100_000_000
		digits := 0
		for idx < len(s) && s[idx] >= '0' && s[idx] <= '9' && digits < 6 {
			nsec += int(s[idx]-'0') * mult
			mult /= 10
			idx++
			digits++
		}
		if digits == 0 {
			return time.Time{}, false
		}
	}

	// 遇到 Z 或 +/-HH:MM 显式时区时回退到标准解析器，保证 RFC3339 兼容
	if idx < len(s) && (s[idx] == 'Z' || s[idx] == '+' || s[idx] == '-') {
		match := tsPrefixRe.FindStringSubmatch(line)
		if match == nil {
			return time.Time{}, false
		}
		return parseTimestamp(match[1]), true
	}

	if hasBracket {
		if idx >= len(s) || s[idx] != ']' {
			return time.Time{}, false
		}
		idx++
	}
	if idx >= len(s) || (s[idx] != ' ' && s[idx] != '\t') {
		return time.Time{}, false
	}

	return time.Date(year, time.Month(month), day, hour, minute, sec, nsec, time.Local).UTC(), true
}

// probeTimestampAt 从给定字节偏移向后探测第一条带标准时间戳的日志行。
func probeTimestampAt(f *os.File, offset, fileSize int64) (time.Time, int64, bool) {
	if offset < 0 {
		offset = 0
	}
	if offset >= fileSize {
		return time.Time{}, offset, false
	}
	if _, err := f.Seek(offset, io.SeekStart); err != nil {
		return time.Time{}, offset, false
	}
	reader := bufio.NewReaderSize(f, 32*1024)
	pos := offset
	if offset > 0 {
		// 跳过落在行中的半行
		partial, err := reader.ReadString('\n')
		pos += int64(len(partial))
		if err != nil && len(partial) == 0 {
			return time.Time{}, pos, false
		}
	}

	readBytes := 0
	for readBytes < maxProbeBytes && pos < fileSize {
		line, err := reader.ReadString('\n')
		if len(line) == 0 && err != nil {
			break
		}
		lineStart := pos
		pos += int64(len(line))
		readBytes += len(line)

		trimmed := strings.TrimRight(line, "\r\n")
		if ts, ok := fastExtractTimestamp(trimmed); ok {
			return ts, lineStart, true
		}
		if err != nil {
			break
		}
	}
	return time.Time{}, pos, false
}

// probeLastTimestamp 读取文件末尾区域并提取最后一条带标准时间戳的日志时间。
func probeLastTimestamp(f *os.File, fileSize int64) (time.Time, bool) {
	windowSizes := []int64{32 * 1024, 256 * 1024, 1024 * 1024}
	for _, win := range windowSizes {
		start := fileSize - win
		if start < 0 {
			start = 0
		}
		if _, err := f.Seek(start, io.SeekStart); err != nil {
			return time.Time{}, false
		}
		reader := bufio.NewReaderSize(f, 32*1024)
		if start > 0 {
			// 跳过可能截断的首半行
			_, _ = reader.ReadString('\n')
		}
		var lastTS time.Time
		found := false
		for {
			line, err := reader.ReadString('\n')
			if len(line) > 0 {
				trimmed := strings.TrimRight(line, "\r\n")
				if ts, ok := fastExtractTimestamp(trimmed); ok {
					lastTS = ts
					found = true
				}
			}
			if err != nil {
				break
			}
		}
		if found {
			return lastTS, true
		}
		if start == 0 {
			break
		}
	}
	return time.Time{}, false
}

// locateTimeRange 利用日志按时间单调递增的特性，在 GB 级单文件上执行 O(log N) 二分定位。
func locateTimeRange(f *os.File, fileSize int64, startTS, endTS time.Time) (scanStart, scanEnd int64, seekUsed, emptyRange bool) {
	if fileSize <= binarySearchStopWindow*2 {
		return 0, fileSize, false, false
	}

	firstTS, _, okFirst := probeTimestampAt(f, 0, fileSize)
	if !okFirst {
		return 0, fileSize, false, false
	}

	lastTS, okLast := probeLastTimestamp(f, fileSize)
	if !okLast || lastTS.Before(firstTS.Add(-5*time.Minute)) {
		return 0, fileSize, false, false
	}

	// 允许 5 分钟时钟/并发写盘抖动容差，明显不在文件时间跨度内时毫秒级直接返回 0 条
	if lastTS.Add(5*time.Minute).Before(startTS) || firstTS.Add(-5*time.Minute).After(endTS) {
		return 0, 0, true, true
	}

	// 1. 二分下界：寻找首个 >= startTS 的区域
	lo, hi := int64(0), fileSize
	for hi-lo > binarySearchStopWindow {
		mid := lo + (hi-lo)/2
		ts, _, ok := probeTimestampAt(f, mid, fileSize)
		if !ok {
			hi = mid
			continue
		}
		if ts.Before(startTS) {
			lo = mid
		} else {
			hi = mid
		}
	}
	scanStart = lo - binarySearchMarginBytes
	if scanStart < 0 {
		scanStart = 0
	}

	// 2. 二分上界：寻找首个 > endTS 的区域
	lo, hi = scanStart, fileSize
	for hi-lo > binarySearchStopWindow {
		mid := lo + (hi-lo)/2
		ts, _, ok := probeTimestampAt(f, mid, fileSize)
		if !ok {
			lo = mid
			continue
		}
		if !ts.After(endTS) {
			lo = mid
		} else {
			hi = mid
		}
	}
	scanEnd = hi + binarySearchMarginBytes
	if scanEnd > fileSize {
		scanEnd = fileSize
	}

	return scanStart, scanEnd, true, false
}

// fastLevelHint 在未执行 ParseLine 正则前，快速过滤明显不属于目标日志级别的原始首行。
func fastLevelHint(rawHead, levelFilter string) bool {
	if levelFilter == "" || levelFilter == "INFO" {
		// ParseLine 默认级别为 INFO，因此不对 INFO 做提前排除
		return true
	}
	// 只检查行首前 80 字节的元数据区，避免扫描整行长报文
	prefix := rawHead
	if len(prefix) > 80 {
		prefix = prefix[:80]
	}
	upper := strings.ToUpper(prefix)
	switch levelFilter {
	case "ERROR":
		return strings.Contains(upper, "ERROR") || strings.Contains(upper, "FATAL") || strings.Contains(upper, "SEVERE")
	case "WARN":
		return strings.Contains(upper, "WARN")
	case "DEBUG":
		return strings.Contains(upper, "DEBUG") || strings.Contains(upper, "TRACE")
	default:
		return true
	}
}

// SearchLogFile 对单个大日志文件执行时间二分定位、快筛前置与支持游标续扫的流式全文检索。
func SearchLogFile(parentCtx context.Context, filePath string, req SearchRequest) (SearchResult, error) {
	started := time.Now()
	limit := req.Limit
	if limit <= 0 {
		limit = defaultSearchLimit
	}
	limit = clampInt(limit, 1, maxSearchLimit)
	contextLines := clampInt(req.ContextLines, 0, maxSearchContextLines)
	maxSeconds := req.MaxSeconds
	if maxSeconds <= 0 {
		maxSeconds = defaultSearchMaxSeconds
	}
	maxSeconds = clampInt(maxSeconds, 3, maxSearchMaxSeconds)

	req.Limit = limit
	req.ContextLines = contextLines
	req.MaxSeconds = maxSeconds

	res := SearchResult{
		SourceFile:     filepath.Base(filePath),
		CommandPreview: BuildEquivalentCommand(filePath, req),
		Entries:        []SearchMatch{},
	}

	startTS, endTS, hasStart, hasEnd, err := resolveSearchWindow(req)
	if err != nil {
		return res, err
	}

	levelFilter := strings.ToUpper(strings.TrimSpace(req.Level))
	if levelFilter == "ALL" {
		levelFilter = ""
	}
	if levelFilter != "" {
		levelFilter = normalizeLevel(levelFilter)
	}

	keyword := strings.TrimSpace(req.Keyword)
	var re *regexp.Regexp
	var lowerKeyword string
	if keyword != "" {
		if req.IsRegex {
			pattern := keyword
			if !req.CaseSensitive {
				pattern = "(?i)" + pattern
			}
			compiled, err := regexp.Compile(pattern)
			if err != nil {
				return res, fmt.Errorf("invalid regex %q: %w", keyword, err)
			}
			re = compiled
		} else if !req.CaseSensitive {
			lowerKeyword = strings.ToLower(keyword)
		}
	}

	matchRawText := func(rawHead string, rawStack []string) bool {
		if keyword == "" {
			return true
		}
		if re != nil {
			if re.MatchString(rawHead) {
				return true
			}
			for _, sl := range rawStack {
				if re.MatchString(sl) {
					return true
				}
			}
			return false
		}
		if req.CaseSensitive {
			if strings.Contains(rawHead, keyword) {
				return true
			}
			for _, sl := range rawStack {
				if strings.Contains(sl, keyword) {
					return true
				}
			}
			return false
		}
		if strings.Contains(strings.ToLower(rawHead), lowerKeyword) {
			return true
		}
		for _, sl := range rawStack {
			if strings.Contains(strings.ToLower(sl), lowerKeyword) {
				return true
			}
		}
		return false
	}

	f, err := os.Open(filePath)
	if err != nil {
		return res, fmt.Errorf("open log file failed: %w", err)
	}
	defer f.Close()

	info, err := f.Stat()
	if err != nil {
		return res, fmt.Errorf("stat log file failed: %w", err)
	}
	fileSize := info.Size()
	res.FileSizeBytes = fileSize
	if fileSize == 0 {
		res.Completed = true
		res.DurationMs = time.Since(started).Milliseconds()
		return res, nil
	}

	isDesc := !strings.EqualFold(strings.TrimSpace(req.Order), "asc")
	isResuming := req.StartOffset > 0
	scanStart := int64(0)
	scanEnd := fileSize

	if isResuming {
		if isDesc {
			// 倒序续扫：固定下界 scanStart，从上一片停下的上界 StartOffset 继续向前扫
			if req.ScanStartOffset > 0 && req.ScanStartOffset < fileSize {
				scanStart = req.ScanStartOffset
			}
			if req.ScanEndOffset > scanStart && req.ScanEndOffset <= fileSize {
				scanEnd = req.ScanEndOffset
			}
			res.SeekUsed = hasStart && hasEnd
			if req.StartOffset <= scanStart {
				res.ScanStartOffset = scanStart
				res.ScanEndOffset = scanEnd
				res.NextOffset = scanStart
				res.Completed = true
				res.DurationMs = time.Since(started).Milliseconds()
				return res, nil
			}
		} else {
			// 正序续扫：直接从上一片精确行首游标继续，不重复二分，也不丢弃首行
			if req.StartOffset >= fileSize {
				res.ScanStartOffset = fileSize
				res.ScanEndOffset = fileSize
				res.NextOffset = fileSize
				res.Completed = true
				res.DurationMs = time.Since(started).Milliseconds()
				return res, nil
			}
			scanStart = req.StartOffset
			if req.ScanEndOffset > scanStart && req.ScanEndOffset <= fileSize {
				scanEnd = req.ScanEndOffset
				res.SeekUsed = hasStart && hasEnd
			}
		}
	} else if hasStart && hasEnd {
		var emptyRange bool
		scanStart, scanEnd, res.SeekUsed, emptyRange = locateTimeRange(f, fileSize, startTS, endTS)
		if emptyRange {
			res.Completed = true
			res.DurationMs = time.Since(started).Milliseconds()
			return res, nil
		}
	}

	res.ScanStartOffset = scanStart
	res.ScanEndOffset = scanEnd

	ctx, cancel := context.WithTimeout(parentCtx, time.Duration(maxSeconds)*time.Second)
	defer cancel()

	sourceName := filepath.Base(filePath)

	// 倒序模式（最新优先）：按 4MB 对齐块从区间末尾向前扫描，单块内正序解析保证堆栈完整再倒序合并
	if isDesc {
		cursorEnd := scanEnd
		if isResuming && req.StartOffset < cursorEnd {
			cursorEnd = req.StartOffset
		}
		approxPayloadBytes := 0

		for cursorEnd > scanStart {
			if ctx.Err() != nil {
				res.Truncated = true
				res.TruncatedReason = "timeout"
				res.Completed = false
				res.NextOffset = cursorEnd
				break
			}

			rawBlockStart := cursorEnd - reverseBlockBytes
			if rawBlockStart < scanStart {
				rawBlockStart = scanStart
			}

			alignedStart := rawBlockStart
			skipInitialPartial := false
			if rawBlockStart > scanStart {
				// 将块左边界对齐到首个时间戳行首，防止把一条多行 Java 堆栈拦腰截断
				if _, tsOffset, ok := probeTimestampAt(f, rawBlockStart, cursorEnd); ok && tsOffset > rawBlockStart && tsOffset < cursorEnd {
					alignedStart = tsOffset
				}
			} else if scanStart > 0 {
				skipInitialPartial = true
			}

			blockMatches, blockScanned, latestBlockTS, hasLatestTS, blockTimedOut := scanSliceCollectAll(
				ctx,
				f,
				alignedStart,
				cursorEnd,
				fileSize,
				skipInitialPartial,
				sourceName,
				startTS,
				endTS,
				hasStart,
				hasEnd,
				levelFilter,
				matchRawText,
				contextLines,
			)
			res.ScannedBytes += blockScanned

			if blockTimedOut {
				res.Truncated = true
				res.TruncatedReason = "timeout"
				res.Completed = false
				res.NextOffset = cursorEnd
				break
			}

			// 将该块命中记录按时间倒序（最新在前）追加进最终结果
			stopped := false
			for i := len(blockMatches) - 1; i >= 0; i-- {
				m := blockMatches[i]
				entrySize := (len(m.Message)+len(m.StackTrace)+len(m.Logger))*13/10 + 160
				for _, l := range m.ContextBefore {
					entrySize += len(l) + 8
				}
				for _, l := range m.ContextAfter {
					entrySize += len(l) + 8
				}

				if len(res.Entries) > 0 && approxPayloadBytes+entrySize > maxSearchPayloadBytes {
					res.Truncated = true
					res.TruncatedReason = "size_limit"
					res.Completed = false
					res.NextOffset = res.Entries[len(res.Entries)-1].ByteOffset
					stopped = true
					break
				}

				res.Entries = append(res.Entries, m)
				approxPayloadBytes += entrySize
				res.TotalMatched = len(res.Entries)

				if len(res.Entries) >= limit {
					res.Truncated = true
					res.TruncatedReason = "limit_reached"
					res.Completed = false
					res.NextOffset = m.ByteOffset
					stopped = true
					break
				}
			}
			if stopped {
				break
			}

			cursorEnd = alignedStart
			if cursorEnd <= scanStart {
				res.Completed = true
				res.NextOffset = scanStart
				break
			}
			if hasStart && hasLatestTS && latestBlockTS.Before(startTS.Add(-2*time.Minute)) {
				res.Completed = true
				res.NextOffset = scanStart
				break
			}
		}

		if !res.Truncated && cursorEnd <= scanStart {
			res.Completed = true
			res.NextOffset = scanStart
		}

		enforceJSONPayloadBudget(&res, maxSearchPayloadBytes, true)
		res.DurationMs = time.Since(started).Milliseconds()
		return res, nil
	}

	if _, err := f.Seek(scanStart, io.SeekStart); err != nil {
		return res, fmt.Errorf("seek log file failed: %w", err)
	}

	reader := bufio.NewReaderSize(f, 256*1024)
	pos := scanStart
	// 仅在首片二分跳转到任意字节处时跳过半行；续扫游标本身就是精确行首
	if scanStart > 0 && !isResuming {
		partial, err := reader.ReadString('\n')
		pos += int64(len(partial))
		if err != nil && len(partial) == 0 {
			res.NextOffset = scanEnd
			res.Completed = true
			res.DurationMs = time.Since(started).Milliseconds()
			return res, nil
		}
	}

	type pendingRaw struct {
		rawHead     string
		rawStack    []string
		stackBytes  int
		startOffset int64
		entryTS     time.Time
		hasTS       bool
		beforeLines []string
	}

	var current *pendingRaw
	recentRing := make([]string, 0, contextLines)
	pushRecent := func(raw string) {
		if contextLines <= 0 {
			return
		}
		clipped := truncateUTF8(raw, maxSearchContextBytes)
		if len(recentRing) >= contextLines {
			copy(recentRing, recentRing[1:])
			recentRing[len(recentRing)-1] = clipped
		} else {
			recentRing = append(recentRing, clipped)
		}
	}

	approxPayloadBytes := 0
	stopScanning := false
	stopResumeOffset := int64(-1)
	timedOut := false

	waitingAfter := make([]int, 0, 8)
	feedAfterContext := func(raw string) {
		if contextLines <= 0 || len(waitingAfter) == 0 {
			return
		}
		clipped := truncateUTF8(raw, maxSearchContextBytes)
		next := waitingAfter[:0]
		for _, idx := range waitingAfter {
			res.Entries[idx].ContextAfter = append(res.Entries[idx].ContextAfter, clipped)
			approxPayloadBytes += len(clipped) + 8
			if len(res.Entries[idx].ContextAfter) < contextLines {
				next = append(next, idx)
			}
		}
		waitingAfter = next
	}

	finalizeCurrent := func() {
		if current == nil {
			return
		}
		cand := current
		current = nil

		if hasStart && cand.hasTS && cand.entryTS.Before(startTS) {
			return
		}
		if hasEnd && cand.hasTS && cand.entryTS.After(endTS) {
			return
		}
		// 快筛前置：未命中级别线索或关键字时直接丢弃，跳过 ParseLine 正则拆解
		if !fastLevelHint(cand.rawHead, levelFilter) {
			return
		}
		if !matchRawText(cand.rawHead, cand.rawStack) {
			return
		}

		var matchEntry SearchMatch
		if cand.hasTS {
			_, parsed := ParseLine(cand.rawHead, sourceName)
			if levelFilter != "" && parsed.Level != levelFilter {
				return
			}
			stackText := ""
			if len(cand.rawStack) > 0 {
				stackText = strings.Join(cand.rawStack, "\n")
			}
			matchEntry = SearchMatch{
				Timestamp:  parsed.Timestamp,
				Level:      parsed.Level,
				Logger:     truncateUTF8(parsed.Logger, 128),
				Source:     sourceName,
				Message:    truncateUTF8(parsed.Message, maxSearchMessageBytes),
				StackTrace: stackText,
				StackLines: len(cand.rawStack),
				ByteOffset: cand.startOffset,
			}
		} else {
			if levelFilter != "" && levelFilter != "INFO" {
				return
			}
			matchEntry = SearchMatch{
				Timestamp:  time.Now().UTC().Format(time.RFC3339Nano),
				Level:      "INFO",
				Source:     sourceName,
				Message:    truncateUTF8(cand.rawHead, maxSearchMessageBytes),
				ByteOffset: cand.startOffset,
			}
		}

		// 预估 JSON 转义与后续 context_after 的体积，提前在扫描阶段平滑截断
		beforeBytes := 0
		for _, l := range cand.beforeLines {
			beforeBytes += len(l) + 8
		}
		entrySize := (len(matchEntry.Message)+len(matchEntry.StackTrace)+len(matchEntry.Logger))*13/10 + 160 + beforeBytes
		if contextLines > 0 {
			entrySize += beforeBytes
		}
		if len(res.Entries) > 0 && approxPayloadBytes+entrySize > maxSearchPayloadBytes {
			res.Truncated = true
			res.TruncatedReason = "size_limit"
			stopScanning = true
			return
		}

		if len(cand.beforeLines) > 0 {
			matchEntry.ContextBefore = cand.beforeLines
		}
		res.Entries = append(res.Entries, matchEntry)
		approxPayloadBytes += entrySize
		res.TotalMatched = len(res.Entries)
		if contextLines > 0 {
			waitingAfter = append(waitingAfter, len(res.Entries)-1)
		}
		if len(res.Entries) >= limit {
			res.Truncated = true
			res.TruncatedReason = "limit_reached"
			stopScanning = true
		}
	}

	lineCounter := 0
	pastEndConsecutive := 0

	for pos < scanEnd {
		if lineCounter&1023 == 0 {
			if ctx.Err() != nil {
				timedOut = true
				res.Truncated = true
				res.TruncatedReason = "timeout"
				break
			}
		}
		lineCounter++

		rawChunk, readErr := reader.ReadString('\n')
		if len(rawChunk) == 0 && readErr != nil {
			break
		}
		lineStart := pos
		pos += int64(len(rawChunk))
		res.ScannedBytes += int64(len(rawChunk))

		trimmed := strings.TrimRight(rawChunk, "\r\n")
		if strings.TrimSpace(trimmed) == "" {
			if readErr != nil {
				break
			}
			continue
		}

		if stopScanning {
			feedAfterContext(trimmed)
			if len(waitingAfter) == 0 {
				break
			}
			if readErr != nil {
				break
			}
			continue
		}

		if ts, isTS := fastExtractTimestamp(trimmed); isTS {
			finalizeCurrent()
			feedAfterContext(trimmed)
			if stopScanning {
				if stopResumeOffset < 0 {
					stopResumeOffset = lineStart
				}
				if len(waitingAfter) == 0 {
					break
				}
				continue
			}

			if hasEnd && ts.After(endTS.Add(2*time.Minute)) {
				pastEndConsecutive++
				if pastEndConsecutive >= 10 {
					break
				}
			} else {
				pastEndConsecutive = 0
			}

			if (hasStart && ts.Before(startTS)) || (hasEnd && ts.After(endTS)) {
				pushRecent(trimmed)
				if readErr != nil {
					break
				}
				continue
			}

			var beforeCopy []string
			if contextLines > 0 && len(recentRing) > 0 {
				beforeCopy = make([]string, len(recentRing))
				copy(beforeCopy, recentRing)
			}
			current = &pendingRaw{
				rawHead:     trimmed,
				startOffset: lineStart,
				entryTS:     ts,
				hasTS:       true,
				beforeLines: beforeCopy,
			}
			pushRecent(trimmed)
		} else {
			feedAfterContext(trimmed)
			if current != nil {
				if len(current.rawStack) < 120 && current.stackBytes < 12000 {
					current.rawStack = append(current.rawStack, trimmed)
					current.stackBytes += len(trimmed) + 1
				}
			} else if !hasStart && !hasEnd {
				var beforeCopy []string
				if contextLines > 0 && len(recentRing) > 0 {
					beforeCopy = make([]string, len(recentRing))
					copy(beforeCopy, recentRing)
				}
				current = &pendingRaw{
					rawHead:     trimmed,
					startOffset: lineStart,
					hasTS:       false,
					beforeLines: beforeCopy,
				}
				finalizeCurrent()
			}
			pushRecent(trimmed)
		}

		if readErr != nil {
			break
		}
	}

	if timedOut {
		// 超时中断时，若正处在某条日志的堆栈读取中途，则将游标回退到该条起始偏移，确保下一片续扫零丢失、零重复
		if current != nil {
			res.NextOffset = current.startOffset
		} else {
			res.NextOffset = pos
		}
		res.Completed = false
	} else {
		if !stopScanning {
			finalizeCurrent()
		}
		if stopScanning {
			if stopResumeOffset >= 0 {
				res.NextOffset = stopResumeOffset
			} else {
				res.NextOffset = pos
			}
			res.Completed = false
		} else {
			res.NextOffset = scanEnd
			res.Completed = true
		}
	}

	enforceJSONPayloadBudget(&res, maxSearchPayloadBytes, false)
	res.DurationMs = time.Since(started).Milliseconds()
	return res, nil
}

// scanSliceCollectAll 顺序扫描单个对齐块 [sliceStart, sliceEnd)，收集块内全部命中日志（含多行堆栈与上下文），供倒序分块扫描复用。
func scanSliceCollectAll(
	ctx context.Context,
	f *os.File,
	sliceStart int64,
	sliceEnd int64,
	fileSize int64,
	skipInitialPartial bool,
	sourceName string,
	startTS time.Time,
	endTS time.Time,
	hasStart bool,
	hasEnd bool,
	levelFilter string,
	matchRawText func(rawHead string, rawStack []string) bool,
	contextLines int,
) (matches []SearchMatch, scanned int64, latestTS time.Time, hasLatestTS bool, timedOut bool) {
	if _, err := f.Seek(sliceStart, io.SeekStart); err != nil {
		return nil, 0, time.Time{}, false, false
	}

	reader := bufio.NewReaderSize(f, 256*1024)
	pos := sliceStart
	if skipInitialPartial && sliceStart > 0 {
		partial, err := reader.ReadString('\n')
		pos += int64(len(partial))
		if err != nil && len(partial) == 0 {
			return nil, 0, time.Time{}, false, false
		}
	}

	type rawBlockEntry struct {
		rawHead     string
		rawStack    []string
		stackBytes  int
		startOffset int64
		entryTS     time.Time
		hasTS       bool
		beforeLines []string
	}

	var current *rawBlockEntry
	recentRing := make([]string, 0, contextLines)
	pushRecent := func(raw string) {
		if contextLines <= 0 {
			return
		}
		clipped := truncateUTF8(raw, maxSearchContextBytes)
		if len(recentRing) >= contextLines {
			copy(recentRing, recentRing[1:])
			recentRing[len(recentRing)-1] = clipped
		} else {
			recentRing = append(recentRing, clipped)
		}
	}

	waitingAfter := make([]int, 0, 8)
	feedAfter := func(raw string) {
		if contextLines <= 0 || len(waitingAfter) == 0 {
			return
		}
		clipped := truncateUTF8(raw, maxSearchContextBytes)
		next := waitingAfter[:0]
		for _, idx := range waitingAfter {
			matches[idx].ContextAfter = append(matches[idx].ContextAfter, clipped)
			if len(matches[idx].ContextAfter) < contextLines {
				next = append(next, idx)
			}
		}
		waitingAfter = next
	}

	finalize := func() {
		if current == nil {
			return
		}
		cand := current
		current = nil

		if hasStart && cand.hasTS && cand.entryTS.Before(startTS) {
			return
		}
		if hasEnd && cand.hasTS && cand.entryTS.After(endTS) {
			return
		}
		if !fastLevelHint(cand.rawHead, levelFilter) {
			return
		}
		if !matchRawText(cand.rawHead, cand.rawStack) {
			return
		}

		var entry SearchMatch
		if cand.hasTS {
			_, parsed := ParseLine(cand.rawHead, sourceName)
			if levelFilter != "" && parsed.Level != levelFilter {
				return
			}
			stackText := ""
			if len(cand.rawStack) > 0 {
				stackText = strings.Join(cand.rawStack, "\n")
			}
			entry = SearchMatch{
				Timestamp:  parsed.Timestamp,
				Level:      parsed.Level,
				Logger:     truncateUTF8(parsed.Logger, 128),
				Source:     sourceName,
				Message:    truncateUTF8(parsed.Message, maxSearchMessageBytes),
				StackTrace: stackText,
				StackLines: len(cand.rawStack),
				ByteOffset: cand.startOffset,
			}
		} else {
			if levelFilter != "" && levelFilter != "INFO" {
				return
			}
			entry = SearchMatch{
				Timestamp:  time.Now().UTC().Format(time.RFC3339Nano),
				Level:      "INFO",
				Source:     sourceName,
				Message:    truncateUTF8(cand.rawHead, maxSearchMessageBytes),
				ByteOffset: cand.startOffset,
			}
		}
		if len(cand.beforeLines) > 0 {
			entry.ContextBefore = cand.beforeLines
		}
		matches = append(matches, entry)
		if contextLines > 0 {
			waitingAfter = append(waitingAfter, len(matches)-1)
		}
	}

	lineCounter := 0
	for pos < sliceEnd {
		if lineCounter&1023 == 0 && ctx.Err() != nil {
			return matches, scanned, latestTS, hasLatestTS, true
		}
		lineCounter++

		rawChunk, readErr := reader.ReadString('\n')
		if len(rawChunk) == 0 && readErr != nil {
			break
		}
		lineStart := pos
		pos += int64(len(rawChunk))
		scanned += int64(len(rawChunk))

		trimmed := strings.TrimRight(rawChunk, "\r\n")
		if strings.TrimSpace(trimmed) == "" {
			if readErr != nil {
				break
			}
			continue
		}

		if ts, isTS := fastExtractTimestamp(trimmed); isTS {
			if !hasLatestTS || ts.After(latestTS) {
				latestTS = ts
				hasLatestTS = true
			}
			finalize()
			feedAfter(trimmed)

			if (hasStart && ts.Before(startTS)) || (hasEnd && ts.After(endTS)) {
				pushRecent(trimmed)
				if readErr != nil {
					break
				}
				continue
			}

			var beforeCopy []string
			if contextLines > 0 && len(recentRing) > 0 {
				beforeCopy = make([]string, len(recentRing))
				copy(beforeCopy, recentRing)
			}
			current = &rawBlockEntry{
				rawHead:     trimmed,
				startOffset: lineStart,
				entryTS:     ts,
				hasTS:       true,
				beforeLines: beforeCopy,
			}
			pushRecent(trimmed)
		} else {
			feedAfter(trimmed)
			if current != nil {
				if len(current.rawStack) < 120 && current.stackBytes < 12000 {
					current.rawStack = append(current.rawStack, trimmed)
					current.stackBytes += len(trimmed) + 1
				}
			} else if !hasStart && !hasEnd {
				var beforeCopy []string
				if contextLines > 0 && len(recentRing) > 0 {
					beforeCopy = make([]string, len(recentRing))
					copy(beforeCopy, recentRing)
				}
				current = &rawBlockEntry{
					rawHead:     trimmed,
					startOffset: lineStart,
					hasTS:       false,
					beforeLines: beforeCopy,
				}
				finalize()
			}
			pushRecent(trimmed)
		}

		if readErr != nil {
			break
		}
	}

	finalize()

	// 若块末尾有命中记录仍需补齐后续上下文行，且文件后面还有内容，向后多读少量行补齐
	if contextLines > 0 && len(waitingAfter) > 0 && pos < fileSize {
		for extra := 0; extra < contextLines*3 && len(waitingAfter) > 0 && pos < fileSize; extra++ {
			rawChunk, readErr := reader.ReadString('\n')
			if len(rawChunk) == 0 && readErr != nil {
				break
			}
			pos += int64(len(rawChunk))
			trimmed := strings.TrimRight(rawChunk, "\r\n")
			if strings.TrimSpace(trimmed) != "" {
				feedAfter(trimmed)
			}
			if readErr != nil {
				break
			}
		}
	}

	return matches, scanned, latestTS, hasLatestTS, false
}
