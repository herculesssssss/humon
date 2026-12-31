package sender

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"sync"
	"time"

	"github.com/herculesssssss/humon/agent/internal/collector"
	"github.com/herculesssssss/humon/agent/internal/config"
)

// Options 配置发送客户端的 TLS 证书与断网内存补推缓冲上限。
type Options struct {
	CACertFile         string
	InsecureSkipVerify bool
	UserAgent          string
	MaxQueuedMetrics   int
	MaxQueuedLogs      int
	MaxRetries         int
	BaseDelay          time.Duration
}

type queuedBatch struct {
	endpoint string
	body     []byte
}

// Client 负责将采集数据包通过 HTTP Push 上报至 Humon 服务端，内置服务端重启期间的内存环形补推队列。
type Client struct {
	serverURL        string
	token            string
	userAgent        string
	httpClient       *http.Client
	pollClient       *http.Client
	maxRetries       int
	baseDelay        time.Duration
	maxQueuedMetrics int
	maxQueuedLogs    int

	mu          sync.Mutex
	metricQueue []queuedBatch
	logQueue    []queuedBatch
}

// AgentTask 表示服务端通过长轮询下发给 Agent 的一次性按需任务（如日志全文检索）。
type AgentTask struct {
	TaskID   string          `json:"task_id"`
	TaskType string          `json:"task_type"`
	Payload  json.RawMessage `json:"payload"`
}

func NewClient(serverURL, token string) *Client {
	c, _ := NewClientWithOptions(serverURL, token, Options{})
	return c
}

func NewClientWithOptions(serverURL, token string, opts Options) (*Client, error) {
	tlsCfg := &tls.Config{
		MinVersion:         tls.VersionTLS12,
		InsecureSkipVerify: opts.InsecureSkipVerify,
	}
	if opts.CACertFile != "" {
		pemData, err := os.ReadFile(opts.CACertFile)
		if err != nil {
			return nil, fmt.Errorf("read ca cert %s: %w", opts.CACertFile, err)
		}
		pool, err := x509.SystemCertPool()
		if err != nil || pool == nil {
			pool = x509.NewCertPool()
		}
		if !pool.AppendCertsFromPEM(pemData) {
			return nil, fmt.Errorf("invalid CA certificate PEM: %s", opts.CACertFile)
		}
		tlsCfg.RootCAs = pool
	}

	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = tlsCfg

	maxRetries := opts.MaxRetries
	if maxRetries <= 0 {
		maxRetries = 3
	}
	baseDelay := opts.BaseDelay
	if baseDelay <= 0 {
		baseDelay = 400 * time.Millisecond
	}
	maxMetrics := opts.MaxQueuedMetrics
	if maxMetrics <= 0 {
		maxMetrics = 30
	}
	maxLogs := opts.MaxQueuedLogs
	if maxLogs <= 0 {
		maxLogs = 50
	}
	ua := opts.UserAgent
	if ua == "" {
		ua = "humon-agent/" + config.Version
	}

	return &Client{
		serverURL: serverURL,
		token:     token,
		userAgent: ua,
		httpClient: &http.Client{
			Timeout:   8 * time.Second,
			Transport: transport,
		},
		pollClient: &http.Client{
			Timeout:   35 * time.Second,
			Transport: transport,
		},
		maxRetries:       maxRetries,
		baseDelay:        baseDelay,
		maxQueuedMetrics: maxMetrics,
		maxQueuedLogs:    maxLogs,
	}, nil
}

// QueuedCounts 返回当前等待补推的指标与日志批次数（供监控或单测验证）。
func (c *Client) QueuedCounts() (metrics int, logs int) {
	c.mu.Lock()
	defer c.mu.Unlock()
	return len(c.metricQueue), len(c.logQueue)
}

func (c *Client) Push(ctx context.Context, payload collector.Payload) error {
	return c.pushWithQueue(ctx, c.serverURL+"/api/ingest", payload, true)
}

func (c *Client) PushLogs(ctx context.Context, payload any) error {
	return c.pushWithQueue(ctx, c.serverURL+"/api/ingest/logs", payload, false)
}

// PollTask 向服务端发起反向长轮询，领取属于当前节点的一次性检索任务。
func (c *Client) PollTask(ctx context.Context, agentKey string, assetKeys []string, waitSeconds int) (*AgentTask, error) {
	if waitSeconds <= 0 {
		waitSeconds = 25
	}
	reqPayload := map[string]any{
		"agent_key":     agentKey,
		"asset_keys":    assetKeys,
		"wait_seconds":  waitSeconds,
		"agent_version": config.Version,
	}
	body, err := json.Marshal(reqPayload)
	if err != nil {
		return nil, fmt.Errorf("marshal poll request: %w", err)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.serverURL+"/api/agent/tasks/poll", bytes.NewReader(body))
	if err != nil {
		return nil, fmt.Errorf("build poll request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+c.token)
	req.Header.Set("User-Agent", c.userAgent)

	resp, err := c.pollClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	respBody, err := io.ReadAll(io.LimitReader(resp.Body, 256*1024))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("poll returned %d: %s", resp.StatusCode, string(respBody))
	}

	var parsed struct {
		Task *AgentTask `json:"task"`
	}
	if err := json.Unmarshal(respBody, &parsed); err != nil {
		return nil, fmt.Errorf("decode poll response: %w", err)
	}
	return parsed.Task, nil
}

// SubmitTaskResult 将本地检索结果回传至 Humon 服务端。
func (c *Client) SubmitTaskResult(ctx context.Context, taskID, agentKey string, result any) error {
	body, err := json.Marshal(map[string]any{
		"agent_key": agentKey,
		"result":    result,
	})
	if err != nil {
		return fmt.Errorf("marshal task result: %w", err)
	}
	endpoint := fmt.Sprintf("%s/api/agent/tasks/%s/result", c.serverURL, taskID)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return fmt.Errorf("build task result request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+c.token)
	req.Header.Set("User-Agent", c.userAgent)

	resp, err := c.pollClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 1024))
		return fmt.Errorf("submit task result returned %d: %s", resp.StatusCode, string(respBody))
	}
	return nil
}

type nonRetryableError struct {
	err error
}

func (e nonRetryableError) Error() string { return e.err.Error() }
func (e nonRetryableError) Unwrap() error { return e.err }

func (c *Client) pushWithQueue(ctx context.Context, endpoint string, payload any, isMetric bool) error {
	body, err := json.Marshal(payload)
	if err != nil {
		return fmt.Errorf("marshal payload: %w", err)
	}

	// 先将新批次按序入队（有上限环形淘汰最旧批次），再尽量把积压与当前批次一次补推干净
	c.mu.Lock()
	if isMetric {
		c.metricQueue = appendBounded(c.metricQueue, queuedBatch{endpoint: endpoint, body: body}, c.maxQueuedMetrics)
	} else {
		c.logQueue = appendBounded(c.logQueue, queuedBatch{endpoint: endpoint, body: body}, c.maxQueuedLogs)
	}
	c.mu.Unlock()

	return c.drainQueue(ctx, isMetric)
}

func appendBounded(q []queuedBatch, item queuedBatch, limit int) []queuedBatch {
	if len(q) >= limit {
		q = q[len(q)-limit+1:]
	}
	return append(q, item)
}

func (c *Client) drainQueue(ctx context.Context, isMetric bool) error {
	for {
		c.mu.Lock()
		var item queuedBatch
		var empty bool
		if isMetric {
			if len(c.metricQueue) == 0 {
				empty = true
			} else {
				item = c.metricQueue[0]
			}
		} else {
			if len(c.logQueue) == 0 {
				empty = true
			} else {
				item = c.logQueue[0]
			}
		}
		c.mu.Unlock()
		if empty {
			return nil
		}

		err := c.postRaw(ctx, item.endpoint, item.body)
		if err == nil {
			c.mu.Lock()
			if isMetric && len(c.metricQueue) > 0 {
				c.metricQueue = c.metricQueue[1:]
			} else if !isMetric && len(c.logQueue) > 0 {
				c.logQueue = c.logQueue[1:]
			}
			c.mu.Unlock()
			continue
		}

		// 4xx 客户端参数/鉴权错误直接丢弃该条防止永久堵死队列，瞬时网络/5xx 保留待下轮补推
		var nonRetry nonRetryableError
		if errors.As(err, &nonRetry) {
			c.mu.Lock()
			if isMetric && len(c.metricQueue) > 0 {
				c.metricQueue = c.metricQueue[1:]
			} else if !isMetric && len(c.logQueue) > 0 {
				c.logQueue = c.logQueue[1:]
			}
			c.mu.Unlock()
		}
		return err
	}
}

func (c *Client) postRaw(ctx context.Context, endpoint string, body []byte) error {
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
			return nonRetryableError{err: fmt.Errorf("build request: %w", err)}
		}
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Authorization", "Bearer "+c.token)
		req.Header.Set("User-Agent", c.userAgent)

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
		// 4xx 客户端鉴权/参数错误无需重试
		if resp.StatusCode >= 400 && resp.StatusCode < 500 {
			return nonRetryableError{
				err: fmt.Errorf("server rejected payload (%d): %s", resp.StatusCode, string(respBody)),
			}
		}
		lastErr = fmt.Errorf("server returned %d: %s", resp.StatusCode, string(respBody))
	}
	return lastErr
}
