package sender

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"sync/atomic"
	"testing"
	"time"

	"github.com/herculesssssss/humon/agent/internal/collector"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) {
	return f(r)
}

func TestPushRetriesTransientServerErrorAndSendsAuth(t *testing.T) {
	var attempts int32
	var receivedAuth string
	var receivedURL string
	var receivedPayload collector.Payload

	client := NewClient("http://humon.example.internal:8000", "secret-token")
	client.baseDelay = 10 * time.Millisecond
	client.httpClient = &http.Client{
		Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
			n := atomic.AddInt32(&attempts, 1)
			receivedAuth = r.Header.Get("Authorization")
			receivedURL = r.URL.String()
			if n == 1 {
				return &http.Response{
					StatusCode: http.StatusBadGateway,
					Body:       io.NopCloser(bytes.NewBufferString("bad gateway")),
					Header:     make(http.Header),
				}, nil
			}
			if err := json.NewDecoder(r.Body).Decode(&receivedPayload); err != nil {
				t.Fatalf("decode payload failed: %v", err)
			}
			return &http.Response{
				StatusCode: http.StatusOK,
				Body:       io.NopCloser(bytes.NewBufferString(`{"status":"accepted"}`)),
				Header:     make(http.Header),
			}, nil
		}),
	}

	err := client.Push(context.Background(), collector.Payload{
		AssetKey: "host-01",
		Name:     "host-01",
		Env:      "prod",
		Category: "infra",
		Metrics:  []collector.MetricItem{{Name: "infra.node.up", Value: 1}},
	})
	if err != nil {
		t.Fatalf("expected retry success, got %v", err)
	}
	if atomic.LoadInt32(&attempts) != 2 {
		t.Fatalf("expected 2 attempts, got %d", attempts)
	}
	if receivedURL != "http://humon.example.internal:8000/api/ingest" {
		t.Fatalf("unexpected url: %s", receivedURL)
	}
	if receivedAuth != "Bearer secret-token" {
		t.Fatalf("unexpected auth header: %s", receivedAuth)
	}
	if receivedPayload.AssetKey != "host-01" {
		t.Fatalf("unexpected asset_key: %s", receivedPayload.AssetKey)
	}
}
