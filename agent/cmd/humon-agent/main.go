package main

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"math/rand"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"sync"
	"syscall"
	"time"

	"github.com/herculesssssss/humon/agent/internal/collector"
	"github.com/herculesssssss/humon/agent/internal/config"
	"github.com/herculesssssss/humon/agent/internal/logtail"
	"github.com/herculesssssss/humon/agent/internal/sender"
	"github.com/herculesssssss/humon/agent/internal/servicewatch"
)

func resolveStateFilePath(configured string) string {
	if configured != "" {
		return configured
	}
	defaultPath := "/var/lib/humon-agent/offsets.json"
	if err := os.MkdirAll(filepath.Dir(defaultPath), 0o755); err == nil {
		return defaultPath
	}
	return filepath.Join(os.TempDir(), "humon-agent-offsets.json")
}

// serviceCatalog 管理本机服务清单，支持修改 --services-file 后自动热加载。
type serviceCatalog struct {
	mu       sync.Mutex
	envSpecs []config.ServiceSpec
	filePath string
	lastMod  time.Time
	cached   []config.ServiceSpec
}

func newServiceCatalog(envSpecs []config.ServiceSpec, filePath string) *serviceCatalog {
	c := &serviceCatalog{
		envSpecs: envSpecs,
		filePath: filePath,
		cached:   config.MergeServiceSpecs(envSpecs, nil),
	}
	c.Current()
	return c
}

func (c *serviceCatalog) Current() []config.ServiceSpec {
	c.mu.Lock()
	defer c.mu.Unlock()

	if c.filePath == "" {
		return c.cached
	}
	info, err := os.Stat(c.filePath)
	if err != nil {
		return c.cached
	}
	if !c.lastMod.IsZero() && info.ModTime().Equal(c.lastMod) {
		return c.cached
	}
	fromFile, err := config.LoadServicesFile(c.filePath)
	if err != nil {
		log.Printf("[humon-agent] failed to reload services file %s: %v", c.filePath, err)
		return c.cached
	}
	merged := config.MergeServiceSpecs(c.envSpecs, fromFile)
	if !c.lastMod.IsZero() {
		log.Printf("[humon-agent] hot-reloaded services file %s (%d services)", c.filePath, len(merged))
	}
	c.lastMod = info.ModTime()
	c.cached = merged
	return c.cached
}

type logTarget struct {
	assetKey  string
	name      string
	target    string
	assetType string
	labels    map[string]string
	filePath  string
}

func buildLogTargets(cfg config.Config, hostTarget string, services []config.ServiceSpec) []logTarget {
	seen := make(map[string]bool)
	var out []logTarget

	// 1. 优先绑定服务清单中声明了 log 路径的服务（与端口/进程监控共用同一 asset_key）
	for _, svc := range services {
		if svc.LogPath == "" {
			continue
		}
		assetKey := config.BuildServiceAssetKey(cfg.Env, svc.Name, hostTarget)
		dedupKey := assetKey + "|" + svc.LogPath
		if seen[dedupKey] {
			continue
		}
		seen[dedupKey] = true
		out = append(out, logTarget{
			assetKey:  assetKey,
			name:      svc.Name,
			target:    fmt.Sprintf("%s:%d", hostTarget, svc.Port),
			assetType: svc.Runtime,
			labels: map[string]string{
				"service": svc.Name,
				"host":    hostTarget,
				"port":    strconv.Itoa(svc.Port),
				"runtime": svc.Runtime,
			},
			filePath: svc.LogPath,
		})
	}

	// 2. 兼容独立 --log-sources / HUMON_LOG_SOURCES 配置
	for _, spec := range cfg.LogSources {
		dedupKey := spec.AssetKey + "|" + spec.FilePath
		if seen[dedupKey] {
			continue
		}
		seen[dedupKey] = true
		out = append(out, logTarget{
			assetKey:  spec.AssetKey,
			name:      spec.AssetKey,
			target:    hostTarget,
			assetType: "java",
			labels:    map[string]string{"runtime": "java", "host": cfg.Name},
			filePath:  spec.FilePath,
		})
	}
	return out
}

func main() {
	cfg, err := config.Load(os.Args[1:])
	if err != nil {
		log.Fatalf("[humon-agent] invalid config: %v", err)
	}
	if cfg.ShowVersion {
		fmt.Printf("humon-agent %s\n", config.Version)
		return
	}

	target := cfg.Target
	if target == "" {
		target = collector.DetectPrimaryIP()
	}
	if target == "" {
		target = cfg.Name
	}
	labels := collector.DefaultLabels(cfg.Labels)
	hostCollector := collector.NewHostCollector(cfg.DiskPath, cfg.WatchProcs...)
	catalog := newServiceCatalog(cfg.WatchServices, cfg.ServicesFile)
	svcWatcher := servicewatch.NewWatcher()

	pushClient, err := sender.NewClientWithOptions(cfg.ServerURL, cfg.Token, sender.Options{
		CACertFile:         cfg.CACertFile,
		InsecureSkipVerify: cfg.InsecureSkipVerify,
		UserAgent:          "humon-agent/" + config.Version,
	})
	if err != nil {
		log.Fatalf("[humon-agent] invalid TLS/client config: %v", err)
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	pushOnce := func() error {
		metrics, err := hostCollector.Collect(ctx)
		if err != nil {
			return err
		}
		payload := collector.Payload{
			AssetKey:        cfg.AssetKey,
			Name:            cfg.Name,
			Env:             cfg.Env,
			Category:        "infra",
			AssetType:       "host",
			Target:          target,
			Labels:          labels,
			AgentVersion:    config.Version,
			IntervalSeconds: int(cfg.Interval.Seconds()),
			CollectedAt:     time.Now().UTC().Format(time.RFC3339),
			Metrics:         metrics,
		}
		hostErr := pushClient.Push(ctx, payload)

		// 同步采集并上报本机配置的服务实例（端口存活 + 单进程 CPU/内存）
		svcSpecs := catalog.Current()
		if len(svcSpecs) > 0 {
			svcPayloads := svcWatcher.Collect(ctx, svcSpecs, cfg.Env, target, labels, int(cfg.Interval.Seconds()))
			for _, sp := range svcPayloads {
				if err := pushClient.Push(ctx, sp); err != nil {
					log.Printf("[humon-agent] service push failed asset=%s: %v", sp.AssetKey, err)
				}
			}
		}
		return hostErr
	}

	initialServices := catalog.Current()
	logTargets := buildLogTargets(cfg, target, initialServices)

	log.Printf("[humon-agent] starting version=%s asset=%s target=%s env=%s server=%s interval=%s services=%d log_targets=%d log_min_level=%s",
		config.Version, cfg.AssetKey, target, cfg.Env, cfg.ServerURL, cfg.Interval, len(initialServices), len(logTargets), cfg.LogMinLevel)

	// 若存在本地日志采集目标（来自 services.yaml 或 HUMON_LOG_SOURCES），启动独立协程持续 tail 并持久化位点
	if len(logTargets) > 0 && !cfg.Once {
		go runLogTailers(ctx, cfg, logTargets, pushClient)
	}
	// 启动反向长轮询任务执行器，支持前端按需触发本机大日志文件全文检索（零入站端口、白名单路径校验）
	if (len(logTargets) > 0 || cfg.ServicesFile != "") && !cfg.Once {
		go runTaskWorker(ctx, cfg, target, catalog, pushClient)
	}

	if err := pushOnce(); err != nil {
		log.Printf("[humon-agent] initial push failed (buffered for retry): %v", err)
		if cfg.Once {
			os.Exit(1)
		}
	} else {
		log.Printf("[humon-agent] initial push succeeded")
		if cfg.Once {
			return
		}
	}

	rng := rand.New(rand.NewSource(time.Now().UnixNano()))
	for {
		// 增加 0~1500ms 随机抖动，避免多台主机同一毫秒齐步打点
		jitter := time.Duration(rng.Intn(1500)) * time.Millisecond
		timer := time.NewTimer(cfg.Interval + jitter)
		select {
		case <-ctx.Done():
			timer.Stop()
			log.Printf("[humon-agent] shutting down gracefully")
			return
		case <-timer.C:
			if err := pushOnce(); err != nil {
				mq, lq := pushClient.QueuedCounts()
				log.Printf("[humon-agent] push failed (buffered metrics=%d logs=%d): %v", mq, lq, err)
			}
		}
	}
}

func runLogTailers(ctx context.Context, cfg config.Config, targets []logTarget, client *sender.Client) {
	statePath := resolveStateFilePath(cfg.StateFile)
	offsetStore := logtail.LoadOffsetStore(statePath)
	log.Printf("[humon-agent] log offset state file: %s", statePath)

	type boundTailer struct {
		meta   logTarget
		tailer *logtail.FileTailer
	}

	bound := make([]boundTailer, 0, len(targets))
	for _, tgt := range targets {
		t := logtail.NewFileTailer(tgt.assetKey, tgt.filePath, cfg.LogFromBeginning)
		t.SetMinLevel(cfg.LogMinLevel)
		if cp, ok := offsetStore.Get(tgt.filePath); ok {
			t.SetCheckpoint(cp)
		}
		bound = append(bound, boundTailer{meta: tgt, tailer: t})
	}

	saveAllOffsets := func() {
		changed := false
		for _, bt := range bound {
			if cp, ok := bt.tailer.Checkpoint(); ok {
				offsetStore.Set(bt.meta.filePath, cp)
				changed = true
			}
		}
		if changed {
			if err := offsetStore.Save(); err != nil {
				log.Printf("[humon-agent] save log offsets failed: %v", err)
			}
		}
	}

	defer func() {
		saveAllOffsets()
		for _, bt := range bound {
			bt.tailer.Close()
		}
	}()

	pushEntries := func(meta logTarget, entries []logtail.LogEntry) {
		const maxBatch = 200
		for start := 0; start < len(entries); start += maxBatch {
			end := start + maxBatch
			if end > len(entries) {
				end = len(entries)
			}
			payload := logtail.LogPayload{
				AssetKey:  meta.assetKey,
				Name:      meta.name,
				Env:       cfg.Env,
				Category:  "service",
				AssetType: meta.assetType,
				Target:    meta.target,
				Labels:    meta.labels,
				Entries:   entries[start:end],
			}
			if err := client.PushLogs(ctx, payload); err != nil {
				log.Printf("[humon-agent] push logs failed asset=%s: %v", meta.assetKey, err)
			}
		}
	}

	ticker := time.NewTicker(1 * time.Second)
	defer ticker.Stop()
	saveCounter := 0

	for {
		select {
		case <-ctx.Done():
			for _, bt := range bound {
				if rem := bt.tailer.Flush(); len(rem) > 0 {
					pushEntries(bt.meta, rem)
				}
			}
			saveAllOffsets()
			return
		case now := <-ticker.C:
			hadNew := false
			for _, bt := range bound {
				if entries := bt.tailer.Poll(now); len(entries) > 0 {
					hadNew = true
					pushEntries(bt.meta, entries)
				}
			}
			saveCounter++
			if hadNew || saveCounter >= 10 {
				saveCounter = 0
				saveAllOffsets()
			}
		}
	}
}

func runTaskWorker(
	ctx context.Context,
	cfg config.Config,
	hostTarget string,
	catalog *serviceCatalog,
	client *sender.Client,
) {
	// 单机最多允许 2 个并发大日志检索，避免影响宿主机 Java 业务磁盘 I/O
	sem := make(chan struct{}, 2)
	backoff := 2 * time.Second

	for {
		if ctx.Err() != nil {
			return
		}
		targets := buildLogTargets(cfg, hostTarget, catalog.Current())
		assetKeys := make([]string, 0, len(targets))
		for _, t := range targets {
			assetKeys = append(assetKeys, t.assetKey)
		}
		if len(assetKeys) == 0 {
			select {
			case <-ctx.Done():
				return
			case <-time.After(5 * time.Second):
				continue
			}
		}

		task, err := client.PollTask(ctx, cfg.AssetKey, assetKeys, 25)
		if err != nil {
			if ctx.Err() != nil {
				return
			}
			select {
			case <-ctx.Done():
				return
			case <-time.After(backoff):
			}
			if backoff < 15*time.Second {
				backoff *= 2
			}
			continue
		}
		backoff = 2 * time.Second
		if task == nil {
			continue
		}

		switch task.TaskType {
		case "log_search":
			select {
			case sem <- struct{}{}:
				go func(t sender.AgentTask) {
					defer func() { <-sem }()
					handleLogSearchTask(ctx, cfg, hostTarget, catalog, client, t)
				}(*task)
			default:
				busyRes := logtail.SearchResult{
					Entries: []logtail.SearchMatch{},
					Error:   "当前主机已有 2 个并发日志检索任务，请稍后重试",
				}
				_ = client.SubmitTaskResult(ctx, task.TaskID, cfg.AssetKey, busyRes)
			}
		default:
			_ = client.SubmitTaskResult(ctx, task.TaskID, cfg.AssetKey, map[string]any{
				"error": fmt.Sprintf("unsupported task_type: %s", task.TaskType),
			})
		}
	}
}

func handleLogSearchTask(
	ctx context.Context,
	cfg config.Config,
	hostTarget string,
	catalog *serviceCatalog,
	client *sender.Client,
	task sender.AgentTask,
) {
	var req logtail.SearchRequest
	if err := json.Unmarshal(task.Payload, &req); err != nil {
		_ = client.SubmitTaskResult(ctx, task.TaskID, cfg.AssetKey, logtail.SearchResult{
			Entries: []logtail.SearchMatch{},
			Error:   fmt.Sprintf("invalid search payload: %v", err),
		})
		return
	}

	// 严格按本机已配置日志白名单解析文件路径，拒绝任意路径读取
	var filePath string
	for _, tgt := range buildLogTargets(cfg, hostTarget, catalog.Current()) {
		if tgt.assetKey == req.AssetKey {
			filePath = tgt.filePath
			break
		}
	}
	if filePath == "" {
		_ = client.SubmitTaskResult(ctx, task.TaskID, cfg.AssetKey, logtail.SearchResult{
			Entries: []logtail.SearchMatch{},
			Error:   fmt.Sprintf("该节点未配置资产 %s 的日志文件路径", req.AssetKey),
		})
		return
	}

	res, err := logtail.SearchLogFile(ctx, filePath, req)
	if err != nil {
		res.Error = err.Error()
	}
	if submitErr := client.SubmitTaskResult(ctx, task.TaskID, cfg.AssetKey, res); submitErr != nil {
		log.Printf("[humon-agent] submit log_search result failed task=%s: %v", task.TaskID, submitErr)
		// 回传极简错误体，避免服务端干等至 504 假超时
		_ = client.SubmitTaskResult(ctx, task.TaskID, cfg.AssetKey, logtail.SearchResult{
			Entries: []logtail.SearchMatch{},
			Error:   fmt.Sprintf("回传检索结果失败: %v", submitErr),
		})
	}
}
