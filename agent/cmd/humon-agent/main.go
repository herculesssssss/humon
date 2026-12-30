package main

import (
	"context"
	"log"
	"math/rand"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/herculesssssss/humon/agent/internal/collector"
	"github.com/herculesssssss/humon/agent/internal/config"
	"github.com/herculesssssss/humon/agent/internal/logtail"
	"github.com/herculesssssss/humon/agent/internal/sender"
)

func main() {
	cfg, err := config.Load(os.Args[1:])
	if err != nil {
		log.Fatalf("[humon-agent] invalid config: %v", err)
	}

	target := cfg.Target
	if target == "" {
		target = collector.DetectPrimaryIP()
	}
	labels := collector.DefaultLabels(cfg.Labels)
	hostCollector := collector.NewHostCollector(cfg.DiskPath, cfg.WatchProcs...)
	pushClient := sender.NewClient(cfg.ServerURL, cfg.Token)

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
			IntervalSeconds: int(cfg.Interval.Seconds()),
			CollectedAt:     time.Now().UTC().Format(time.RFC3339),
			Metrics:         metrics,
		}
		return pushClient.Push(ctx, payload)
	}

	log.Printf("[humon-agent] starting asset=%s env=%s server=%s interval=%s log_sources=%d",
		cfg.AssetKey, cfg.Env, cfg.ServerURL, cfg.Interval, len(cfg.LogSources))

	// 若配置了本地服务日志文件，则启动独立协程持续 tail 并按批次推送至 /api/ingest/logs
	if len(cfg.LogSources) > 0 && !cfg.Once {
		go runLogTailers(ctx, cfg, target, pushClient)
	}

	if err := pushOnce(); err != nil {
		log.Printf("[humon-agent] initial push failed: %v", err)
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
				log.Printf("[humon-agent] push failed: %v", err)
			}
		}
	}
}

func runLogTailers(ctx context.Context, cfg config.Config, hostTarget string, client *sender.Client) {
	tailers := make([]*logtail.FileTailer, 0, len(cfg.LogSources))
	for _, spec := range cfg.LogSources {
		tailers = append(tailers, logtail.NewFileTailer(spec.AssetKey, spec.FilePath, cfg.LogFromBeginning))
	}
	defer func() {
		for _, t := range tailers {
			t.Close()
		}
	}()

	pushEntries := func(t *logtail.FileTailer, entries []logtail.LogEntry) {
		const maxBatch = 200
		for start := 0; start < len(entries); start += maxBatch {
			end := start + maxBatch
			if end > len(entries) {
				end = len(entries)
			}
			payload := logtail.LogPayload{
				AssetKey:  t.AssetKey(),
				Name:      t.AssetKey(),
				Env:       cfg.Env,
				Category:  "service",
				AssetType: "java",
				Target:    hostTarget,
				Labels:    map[string]string{"runtime": "java", "host": cfg.Name},
				Entries:   entries[start:end],
			}
			if err := client.PushLogs(ctx, payload); err != nil {
				log.Printf("[humon-agent] push logs failed asset=%s: %v", t.AssetKey(), err)
			}
		}
	}

	ticker := time.NewTicker(1 * time.Second)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			for _, t := range tailers {
				if rem := t.Flush(); len(rem) > 0 {
					pushEntries(t, rem)
				}
			}
			return
		case now := <-ticker.C:
			for _, t := range tailers {
				if entries := t.Poll(now); len(entries) > 0 {
					pushEntries(t, entries)
				}
			}
		}
	}
}
