package logtail

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestSearchLogFileBinarySeekAndMultilineStack(t *testing.T) {
	dir := t.TempDir()
	logPath := filepath.Join(dir, "arrangework-3.0.log")

	var b strings.Builder
	// 写入超过 300KB 的多天日志，触发二分定位分支
	baseDay1 := time.Date(2026, 12, 29, 8, 0, 0, 0, time.Local)
	for i := 0; i < 1500; i++ {
		ts := baseDay1.Add(time.Duration(i) * 10 * time.Second).Format("2006-01-02 15:04:05.000")
		b.WriteString(fmt.Sprintf("%s INFO  1001 --- [http-nio-9087] c.e.WorkController : routine heartbeat payload padding %04d xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n", ts, i))
	}

	// 目标日期 2026-12-30 的日志（含普通命中与 Java 异常堆栈）
	b.WriteString("2026-12-30 13:59:58.100 INFO  1001 --- [http-nio-9087] c.e.OrderService : before window ORD-9999\n")
	b.WriteString("2026-12-30 14:05:10.123 INFO  1001 --- [http-nio-9087] c.e.OrderService : context before line\n")
	b.WriteString("2026-12-30 14:05:11.200 ERROR 1001 --- [http-nio-9087] c.e.OrderService : failed to submit order ORD-20261230-888\n")
	b.WriteString("java.sql.SQLTransientConnectionException: HikariPool-7 - Connection is not available\n")
	b.WriteString("\tat com.zaxxer.hikari.pool.HikariPool.createTimeoutException(HikariPool.java:696)\n")
	b.WriteString("Caused by: java.net.SocketTimeoutException: Read timed out\n")
	b.WriteString("2026-12-30 14:05:12.500 INFO  1001 --- [http-nio-9087] c.e.OrderService : context after line\n")
	b.WriteString("2026-12-30 14:30:00.000 WARN  1001 --- [http-nio-9087] c.e.OrderService : retry order ORD-20261230-888 succeeded\n")

	baseDay3 := time.Date(2026, 12, 31, 9, 0, 0, 0, time.Local)
	for i := 0; i < 1500; i++ {
		ts := baseDay3.Add(time.Duration(i) * 10 * time.Second).Format("2006-01-02 15:04:05.000")
		b.WriteString(fmt.Sprintf("%s INFO  1001 --- [http-nio-9087] c.e.WorkController : day3 routine heartbeat payload padding %04d yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy\n", ts, i))
	}

	if err := os.WriteFile(logPath, []byte(b.String()), 0o644); err != nil {
		t.Fatalf("write test log: %v", err)
	}

	// 1. 默认倒序（最新优先）：按日期 + 时间段 + 关键字 + 上下文检索
	res, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:         "2026-12-30",
		StartTime:    "14:00",
		EndTime:      "15:00",
		Keyword:      "ord-20261230-888",
		ContextLines: 1,
		Limit:        50,
	})
	if err != nil {
		t.Fatalf("SearchLogFile returned error: %v", err)
	}
	if !res.SeekUsed {
		t.Fatalf("expected binary seek to be used on >128KB file")
	}
	if res.ScannedBytes >= res.FileSizeBytes {
		t.Fatalf("expected binary seek to scan a slice (%d) smaller than whole file (%d)", res.ScannedBytes, res.FileSizeBytes)
	}
	if len(res.Entries) != 2 {
		t.Fatalf("expected 2 matches, got %d (%+v)", len(res.Entries), res.Entries)
	}
	// 默认倒序：Entries[0] 为 14:30:00 WARN，Entries[1] 为 14:05:11 ERROR（含 3 行堆栈与前后上下文）
	if res.Entries[0].Level != "WARN" || res.Entries[1].Level != "ERROR" || res.Entries[1].StackLines != 3 {
		t.Fatalf("unexpected desc order/stack: [0]=%s [1]=%s stackLines=%d", res.Entries[0].Level, res.Entries[1].Level, res.Entries[1].StackLines)
	}
	if len(res.Entries[1].ContextBefore) != 1 || !strings.Contains(res.Entries[1].ContextBefore[0], "context before line") {
		t.Fatalf("unexpected context_before: %+v", res.Entries[1].ContextBefore)
	}
	if len(res.Entries[1].ContextAfter) != 1 || !strings.Contains(res.Entries[1].ContextAfter[0], "context after line") {
		t.Fatalf("unexpected context_after: %+v", res.Entries[1].ContextAfter)
	}

	// 1b. 显式正序（最早优先）：Entries[0] 应为 14:05:11 ERROR
	resAsc, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:      "2026-12-30",
		StartTime: "14:00",
		EndTime:   "15:00",
		Keyword:   "ord-20261230-888",
		Order:     "asc",
		Limit:     50,
	})
	if err != nil {
		t.Fatalf("asc search failed: %v", err)
	}
	if len(resAsc.Entries) != 2 || resAsc.Entries[0].Level != "ERROR" || resAsc.Entries[1].Level != "WARN" {
		t.Fatalf("unexpected asc order: %+v", resAsc.Entries)
	}

	// 2. 搜索栈内关键字 + 仅 ERROR 级别
	resStack, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:    "2026-12-30",
		Level:   "ERROR",
		Keyword: "SocketTimeoutException",
	})
	if err != nil {
		t.Fatalf("stack search error: %v", err)
	}
	if len(resStack.Entries) != 1 {
		t.Fatalf("expected 1 match inside stack trace, got %d", len(resStack.Entries))
	}

	// 3. 查询完全不在文件时间范围内的日期，应 0 字节扫描直接返回
	resEmpty, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:    "2026-12-20",
		Keyword: "heartbeat",
	})
	if err != nil {
		t.Fatalf("out-of-range search error: %v", err)
	}
	if len(resEmpty.Entries) != 0 || resEmpty.ScannedBytes != 0 {
		t.Fatalf("expected instant 0-byte empty result for out-of-range date, got len=%d scanned=%d", len(resEmpty.Entries), resEmpty.ScannedBytes)
	}
}

func TestSearchLogFileRegexAndLimitTruncation(t *testing.T) {
	dir := t.TempDir()
	logPath := filepath.Join(dir, "app.log")
	var b strings.Builder
	for i := 0; i < 30; i++ {
		b.WriteString(fmt.Sprintf("2026-12-31 10:%02d:00.000 WARN  1 --- [main] App : order=ORD-%03d latency=950ms\n", i, i))
	}
	if err := os.WriteFile(logPath, []byte(b.String()), 0o644); err != nil {
		t.Fatal(err)
	}

	res, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:    "2026-12-31",
		Keyword: `ORD-0(1[0-9]|20)`,
		IsRegex: true,
		Limit:   5,
	})
	if err != nil {
		t.Fatalf("regex search failed: %v", err)
	}
	if len(res.Entries) != 5 || !res.Truncated || res.TruncatedReason != "limit_reached" {
		t.Fatalf("expected 5 truncated entries, got len=%d truncated=%v reason=%s", len(res.Entries), res.Truncated, res.TruncatedReason)
	}
	if !strings.Contains(res.CommandPreview, "grep -iE") {
		t.Fatalf("unexpected command preview: %s", res.CommandPreview)
	}
}

func TestSearchLogFileResumableChunkedScan(t *testing.T) {
	dir := t.TempDir()
	logPath := filepath.Join(dir, "huge.log")
	var b strings.Builder
	for i := 0; i < 40; i++ {
		b.WriteString(fmt.Sprintf("2026-12-31 11:%02d:00.000 ERROR 1 --- [main] App : target-event-%02d\n", i, i))
	}
	content := b.String()
	if err := os.WriteFile(logPath, []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}

	// A. 倒序（最新优先）分两段接力续扫：第一段拿最新 15 条（39..25），第二段从 next_offset 续扫剩余 25 条（24..00）
	chunk1, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:    "2026-12-31",
		Keyword: "target-event-",
		Order:   "desc",
		Limit:   15,
	})
	if err != nil {
		t.Fatalf("desc chunk1 failed: %v", err)
	}
	if len(chunk1.Entries) != 15 || chunk1.Completed || chunk1.NextOffset <= 0 {
		t.Fatalf("unexpected desc chunk1: len=%d completed=%v next=%d", len(chunk1.Entries), chunk1.Completed, chunk1.NextOffset)
	}
	if !strings.Contains(chunk1.Entries[0].Message, "target-event-39") {
		t.Fatalf("expected desc chunk1[0] to be target-event-39, got %q", chunk1.Entries[0].Message)
	}

	chunk2, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:            "2026-12-31",
		Keyword:         "target-event-",
		Order:           "desc",
		Limit:           50,
		StartOffset:     chunk1.NextOffset,
		ScanStartOffset: chunk1.ScanStartOffset,
		ScanEndOffset:   chunk1.ScanEndOffset,
	})
	if err != nil {
		t.Fatalf("desc chunk2 failed: %v", err)
	}
	if !chunk2.Completed {
		t.Fatalf("expected desc chunk2 to complete, truncated=%v reason=%s", chunk2.Truncated, chunk2.TruncatedReason)
	}
	if len(chunk1.Entries)+len(chunk2.Entries) != 40 {
		t.Fatalf("expected 40 total unique entries across desc chunks, got %d (%d + %d)", len(chunk1.Entries)+len(chunk2.Entries), len(chunk1.Entries), len(chunk2.Entries))
	}
	if !strings.Contains(chunk2.Entries[0].Message, "target-event-24") {
		t.Fatalf("expected desc chunk2 to resume seamlessly at target-event-24, got %q", chunk2.Entries[0].Message)
	}

	// B. 正序（最早优先）分两段接力续扫：第一段拿最早 15 条（00..14），第二段续扫 15..39
	asc1, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:    "2026-12-31",
		Keyword: "target-event-",
		Order:   "asc",
		Limit:   15,
	})
	if err != nil {
		t.Fatalf("asc chunk1 failed: %v", err)
	}
	asc2, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:          "2026-12-31",
		Keyword:       "target-event-",
		Order:         "asc",
		Limit:         50,
		StartOffset:   asc1.NextOffset,
		ScanEndOffset: asc1.ScanEndOffset,
	})
	if err != nil {
		t.Fatalf("asc chunk2 failed: %v", err)
	}
	if len(asc1.Entries)+len(asc2.Entries) != 40 || !strings.Contains(asc2.Entries[0].Message, "target-event-15") {
		t.Fatalf("unexpected asc resumable result: total=%d first_of_chunk2=%q", len(asc1.Entries)+len(asc2.Entries), asc2.Entries[0].Message)
	}
}

func TestSearchLogFileMultiDayAndOvernightRange(t *testing.T) {
	dir := t.TempDir()
	logPath := filepath.Join(dir, "multi.log")
	var b strings.Builder

	// 写入 3 天数据，其中包含 12-29 23:30 与 12-30 01:30 跨午夜日志
	b.WriteString("2026-12-28 18:00:00.000 INFO 1 --- [main] App : hit-day28\n")
	b.WriteString("2026-12-29 10:00:00.000 INFO 1 --- [main] App : hit-day29-morning\n")
	b.WriteString("2026-12-29 23:30:00.000 WARN 1 --- [main] App : hit-day29-night\n")
	b.WriteString("2026-12-30 01:30:00.000 ERROR 1 --- [main] App : hit-day30-early\n")
	b.WriteString("2026-12-30 16:00:00.000 INFO 1 --- [main] App : hit-day30-afternoon\n")
	b.WriteString("2026-12-31 09:00:00.000 INFO 1 --- [main] App : hit-day31\n")

	if err := os.WriteFile(logPath, []byte(b.String()), 0o644); err != nil {
		t.Fatal(err)
	}

	// 1. 跨两天全天区间 12-29 ~ 12-30
	res, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:    "2026-12-29",
		EndDate: "2026-12-30",
		Keyword: "hit-",
	})
	if err != nil {
		t.Fatalf("multi-day search failed: %v", err)
	}
	if len(res.Entries) != 4 {
		t.Fatalf("expected 4 matches across 12-29..12-30, got %d", len(res.Entries))
	}
	if !strings.Contains(res.CommandPreview, "2026-12-29 00:00:00") || !strings.Contains(res.CommandPreview, "2026-12-30 23:59:59.999") {
		t.Fatalf("unexpected multi-day command preview: %s", res.CommandPreview)
	}

	// 2. 跨午夜时段 12-29 22:00 ~ 12-30 02:00（end_time < start_time 在跨天场景合法）
	overnight, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:      "2026-12-29",
		EndDate:   "2026-12-30",
		StartTime: "22:00:00",
		EndTime:   "02:00:00",
		Keyword:   "hit-",
	})
	if err != nil {
		t.Fatalf("overnight search failed: %v", err)
	}
	if len(overnight.Entries) != 2 {
		t.Fatalf("expected 2 overnight matches, got %d", len(overnight.Entries))
	}

	// 3. end_date 早于 date 应报错
	_, err = SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:    "2026-12-30",
		EndDate: "2026-12-29",
		Keyword: "hit-",
	})
	if err == nil {
		t.Fatalf("expected error when end_date < date")
	}
}

func TestSearchLogFileContext10Limit500StaysUnderServerPayloadLimit(t *testing.T) {
	dir := t.TempDir()
	logPath := filepath.Join(dir, "report.log")
	var b strings.Builder
	// 复现线上 report 服务场景：每条约 450 字节中文 JSON 日志 + 无关键字 + 上下文 ±10 行 + 上限 500 条
	payload := `{"model":"UploadFile","fileName":"【账户余额明细报表[桃园居国际花园十一区商业街][全部][李琴].xlsx】","status":"SUCCESS","payload":"` + strings.Repeat(`"key":"val",`, 20) + `"}`
	for i := 0; i < 600; i++ {
		b.WriteString(fmt.Sprintf("2026-12-30 10:%02d:%02d.123 INFO 1 --- [http-nio-8000] c.g.r.ReportExportServiceImpl : RemoteModelResult #%04d %s\n", (i/60)%60, i%60, i, payload))
	}
	if err := os.WriteFile(logPath, []byte(b.String()), 0o644); err != nil {
		t.Fatal(err)
	}

	res, err := SearchLogFile(context.Background(), logPath, SearchRequest{
		Date:         "2026-12-30",
		EndDate:      "2026-12-31",
		ContextLines: 10,
		Limit:        500,
	})
	if err != nil {
		t.Fatalf("search failed: %v", err)
	}
	rawJSON, err := json.Marshal(map[string]any{"agent_key": "host-1", "result": res})
	if err != nil {
		t.Fatal(err)
	}
	if len(rawJSON) > 1600*1024 {
		t.Fatalf("serialized payload too large: %d bytes (would trigger server 413 and 504 timeout)", len(rawJSON))
	}
	if len(res.Entries) == 0 {
		t.Fatalf("expected non-empty matches")
	}
}
