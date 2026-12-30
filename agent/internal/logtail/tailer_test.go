package logtail

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestFileTailerMergesJavaMultilineStackTraceAndHandlesRotation(t *testing.T) {
	dir := t.TempDir()
	logPath := filepath.Join(dir, "app.log")

	initial := strings.Join([]string{
		"2026-12-30 08:50:01.123  INFO 18231 --- [http-nio-8080-exec-1] c.h.order.OrderController : Order created id=1001",
		"2026-12-30 08:50:02.456 ERROR 18231 --- [http-nio-8080-exec-2] c.h.order.PaymentClient : Payment failed",
		"java.lang.NullPointerException: Cannot invoke method",
		"\tat com.humon.order.PaymentClient.charge(PaymentClient.java:88)",
		"\tat com.humon.order.OrderService.submit(OrderService.java:42)",
		"Caused by: java.net.SocketTimeoutException: read timed out",
		"\t... 12 more",
		"2026-12-30 08:50:03.789  WARN 18231 --- [pool-1] c.z.hikari.pool.HikariPool : Slow connection acquisition",
		"",
	}, "\n")

	if err := os.WriteFile(logPath, []byte(initial), 0o644); err != nil {
		t.Fatalf("write initial log: %v", err)
	}

	tailer := NewFileTailer("order-service", logPath, true)
	defer tailer.Close()

	t0 := time.Date(2026, 12, 30, 8, 50, 4, 0, time.UTC)
	entries := tailer.Poll(t0)
	// 前两条在遇到下一条时间戳行时立即输出，第 3 条在 pending 中待超时落袋
	if len(entries) != 2 {
		t.Fatalf("expected 2 entries on first poll, got %d: %+v", len(entries), entries)
	}
	if entries[0].Level != "INFO" || entries[0].Logger != "c.h.order.OrderController" {
		t.Errorf("unexpected entry 0: %+v", entries[0])
	}
	if entries[1].Level != "ERROR" || entries[1].Message != "Payment failed" {
		t.Errorf("unexpected entry 1: %+v", entries[1])
	}
	if !strings.Contains(entries[1].StackTrace, "NullPointerException") ||
		!strings.Contains(entries[1].StackTrace, "Caused by: java.net.SocketTimeoutException") {
		t.Errorf("expected merged Java stack trace, got: %q", entries[1].StackTrace)
	}

	// 1.5s 后再次 Poll，最后一条 WARN 应自动刷出
	entries2 := tailer.Poll(t0.Add(1500 * time.Millisecond))
	if len(entries2) != 1 || entries2[0].Level != "WARN" {
		t.Fatalf("expected pending WARN to flush after timeout, got %+v", entries2)
	}

	// 模拟 logrotate（重命名旧文件并创建新文件）
	rotatedPath := filepath.Join(dir, "app.log.1")
	if err := os.Rename(logPath, rotatedPath); err != nil {
		t.Fatalf("rename log: %v", err)
	}
	newContent := "2026-12-30 08:51:00.001 DEBUG [main] com.humon.App - Rotated log file started\n"
	if err := os.WriteFile(logPath, []byte(newContent), 0o644); err != nil {
		t.Fatalf("write rotated file: %v", err)
	}

	_ = tailer.Poll(t0.Add(2 * time.Second))
	rotatedEntries := tailer.Flush()
	if len(rotatedEntries) != 1 || rotatedEntries[0].Level != "DEBUG" || !strings.Contains(rotatedEntries[0].Message, "Rotated log file") {
		t.Fatalf("expected tailer to follow rotated file, got %+v", rotatedEntries)
	}
}
