package sender

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/herculesssssss/humon/agent/internal/collector"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) {
	return f(r)
}

func TestSenderBuffersDuringServerRestartAndDrainsInOrder(t *testing.T) {
	var failMode atomic.Bool
	failMode.Store(true)

	var mu sync.Mutex
	var received []string

	client, err := NewClientWithOptions("http://humon.local:8000", "tok", Options{
		MaxRetries:       1,
		BaseDelay:        10 * time.Millisecond,
		MaxQueuedMetrics: 5,
	})
	if err != nil {
		t.Fatalf("create client: %v", err)
	}
	client.httpClient.Transport = roundTripFunc(func(r *http.Request) (*http.Response, error) {
		if failMode.Load() {
			return &http.Response{
				StatusCode: http.StatusServiceUnavailable,
				Body:       io.NopCloser(bytes.NewBufferString("restarting")),
				Header:     make(http.Header),
			}, nil
		}
		var payload collector.Payload
		if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
			return &http.Response{
				StatusCode: http.StatusBadRequest,
				Body:       io.NopCloser(bytes.NewBufferString("bad json")),
				Header:     make(http.Header),
			}, nil
		}
		mu.Lock()
		received = append(received, payload.CollectedAt)
		mu.Unlock()
		return &http.Response{
			StatusCode: http.StatusOK,
			Body:       io.NopCloser(bytes.NewBufferString(`{"status":"accepted"}`)),
			Header:     make(http.Header),
		}, nil
	})

	ctx := context.Background()
	// 服务端重启期间 2 次上报失败 -> 自动进入内存环形队列
	if err := client.Push(ctx, collector.Payload{AssetKey: "a", CollectedAt: "t1"}); err == nil {
		t.Fatalf("expected error while server returns 503")
	}
	if err := client.Push(ctx, collector.Payload{AssetKey: "a", CollectedAt: "t2"}); err == nil {
		t.Fatalf("expected error while server returns 503")
	}
	if mq, _ := client.QueuedCounts(); mq != 2 {
		t.Fatalf("expected 2 buffered metric batches, got %d", mq)
	}

	// 服务端恢复后第 3 次推送应按 t1 -> t2 -> t3 顺序全部补齐
	failMode.Store(false)
	if err := client.Push(ctx, collector.Payload{AssetKey: "a", CollectedAt: "t3"}); err != nil {
		t.Fatalf("expected recovery push to succeed, got %v", err)
	}
	if mq, _ := client.QueuedCounts(); mq != 0 {
		t.Fatalf("expected empty queue after drain, got %d", mq)
	}

	mu.Lock()
	defer mu.Unlock()
	if len(received) != 3 || received[0] != "t1" || received[1] != "t2" || received[2] != "t3" {
		t.Fatalf("expected chronological drain [t1 t2 t3], got %v", received)
	}
}
