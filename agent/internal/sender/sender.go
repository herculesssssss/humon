package sender

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"time"

	"github.com/herculesssssss/humon/agent/internal/collector"
)

// Client 负责将采集数据包通过 HTTP Push 上报至 Humon 服务端。
type Client struct {
	serverURL  string
	token      string
	httpClient *http.Client
	maxRetries int
	baseDelay  time.Duration
}

func NewClient(serverURL, token string) *Client {
	return &Client{
		serverURL: serverURL,
		token:     token,
		httpClient: &http.Client{
			Timeout: 8 * time.Second,
		},
		maxRetries: 3,
		baseDelay:  400 * time.Millisecond,
	}
}

func (c *Client) Push(ctx context.Context, payload collector.Payload) error {
	return c.postJSON(ctx, c.serverURL+"/api/ingest", payload)
}

func (c *Client) PushLogs(ctx context.Context, payload any) error {
	return c.postJSON(ctx, c.serverURL+"/api/ingest/logs", payload)
}

func (c *Client) postJSON(ctx context.Context, endpoint string, payload any) error {
	body, err := json.Marshal(payload)
	if err != nil {
		return fmt.Errorf("marshal payload: %w", err)
	}

	var lastErr error
	for attempt := 0; attempt < c.maxRetries; attempt++ {
		if attempt > 0 {
			backoff := c.baseDelay * time.Duration(1<<(attempt-1))
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(backoff):
			}
		}

		req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
		if err != nil {
			return fmt.Errorf("build request: %w", err)
		}
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Authorization", "Bearer "+c.token)
		req.Header.Set("User-Agent", "humon-agent/0.1.0")

		resp, err := c.httpClient.Do(req)
		if err != nil {
			lastErr = err
			continue
		}
		respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 1024))
		resp.Body.Close()

		if resp.StatusCode >= 200 && resp.StatusCode < 300 {
			return nil
		}
		// 4xx 客户端鉴权/参数错误无需无意义重试
		if resp.StatusCode >= 400 && resp.StatusCode < 500 {
			return fmt.Errorf("server rejected payload (%d): %s", resp.StatusCode, string(respBody))
		}
		lastErr = fmt.Errorf("server returned %d: %s", resp.StatusCode, string(respBody))
	}
	return lastErr
}
