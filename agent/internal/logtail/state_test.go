package logtail

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestCheckpointResumeAndMinLevelFilter(t *testing.T) {
	dir := t.TempDir()
	logPath := filepath.Join(dir, "app.log")
	statePath := filepath.Join(dir, "offsets.json")

	initial := "2026-12-30 10:00:00.100 INFO  1 --- [main] c.h.App : boot info\n" +
		"2026-12-30 10:00:01.200 WARN  1 --- [main] c.h.Pool : slow connection\n"
	if err := os.WriteFile(logPath, []byte(initial), 0o600); err != nil {
		t.Fatalf("write initial log: %v", err)
	}

	// 第一次运行：仅采集 WARN 及以上，并保存偏移位点
	t1 := NewFileTailer("order-service", logPath, true)
	t1.SetMinLevel("WARN")
	now := time.Now()
	entries := t1.Poll(now)
	entries = append(entries, t1.Flush()...)
	if len(entries) != 1 || entries[0].Level != "WARN" {
		t.Fatalf("expected 1 WARN entry after level filtering, got %+v", entries)
	}
	cp, ok := t1.Checkpoint()
	if !ok || cp.Offset <= 0 {
		t.Fatalf("expected valid checkpoint, got ok=%v cp=%+v", ok, cp)
	}
	t1.Close()

	store := LoadOffsetStore(statePath)
	store.Set(logPath, cp)
	if err := store.Save(); err != nil {
		t.Fatalf("save offset store: %v", err)
	}

	// 模拟 Agent 重启期间新写入 1 条 INFO + 1 条带堆栈的 ERROR
	f, err := os.OpenFile(logPath, os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		t.Fatalf("open log for append: %v", err)
	}
	added := "2026-12-30 10:00:05.000 INFO  1 --- [http-1] c.h.Order : ignored info\n" +
		"2026-12-30 10:00:06.000 ERROR 1 --- [http-1] c.h.Pay : timeout\n" +
		"java.net.SocketTimeoutException: connect timed out\n" +
		"\tat com.humon.Pay.call(Pay.java:42)\n"
	_, _ = f.WriteString(added)
	_ = f.Close()

	// 重启后加载状态文件续读：应零重复、零丢失，只输出重启期间新增的 ERROR 及堆栈
	reloaded := LoadOffsetStore(statePath)
	savedCP, found := reloaded.Get(logPath)
	if !found {
		t.Fatalf("expected saved checkpoint in reloaded store")
	}

	t2 := NewFileTailer("order-service", logPath, false)
	t2.SetMinLevel("WARN")
	t2.SetCheckpoint(savedCP)
	resumed := t2.Poll(now.Add(2 * time.Second))
	resumed = append(resumed, t2.Flush()...)
	t2.Close()

	if len(resumed) != 1 {
		t.Fatalf("expected 1 resumed ERROR entry, got %d: %+v", len(resumed), resumed)
	}
	if resumed[0].Level != "ERROR" || resumed[0].StackTrace == "" {
		t.Fatalf("expected ERROR with merged stack trace, got %+v", resumed[0])
	}
}
