package logtail

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sync"
)

// FileCheckpoint 记录单个日志文件的 inode 与读取字节偏移量，支持重启无损续读。
type FileCheckpoint struct {
	Inode  uint64 `json:"inode"`
	Offset int64  `json:"offset"`
}

// OffsetStore 将多个日志文件的读取位点原子化持久化到本地 JSON 状态文件。
type OffsetStore struct {
	mu      sync.Mutex
	path    string
	offsets map[string]FileCheckpoint
}

func LoadOffsetStore(path string) *OffsetStore {
	s := &OffsetStore{
		path:    path,
		offsets: make(map[string]FileCheckpoint),
	}
	if path == "" {
		return s
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return s
	}
	_ = json.Unmarshal(raw, &s.offsets)
	if s.offsets == nil {
		s.offsets = make(map[string]FileCheckpoint)
	}
	return s
}

func (s *OffsetStore) Get(filePath string) (FileCheckpoint, bool) {
	if s == nil {
		return FileCheckpoint{}, false
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	cp, ok := s.offsets[filePath]
	return cp, ok
}

func (s *OffsetStore) Set(filePath string, cp FileCheckpoint) {
	if s == nil {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.offsets[filePath] = cp
}

// Save 采用临时文件 + 原子重命名落盘，避免进程异常退出导致状态文件损坏。
func (s *OffsetStore) Save() error {
	if s == nil || s.path == "" {
		return nil
	}
	s.mu.Lock()
	data, err := json.MarshalIndent(s.offsets, "", "  ")
	s.mu.Unlock()
	if err != nil {
		return err
	}
	dir := filepath.Dir(s.path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	tmp := s.path + ".tmp"
	if err := os.WriteFile(tmp, data, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, s.path)
}
