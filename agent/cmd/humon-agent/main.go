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
	hostCollector := collector.NewHostCollector(cfg.DiskPath)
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

	log.Printf("[humon-agent] starting asset=%s env=%s server=%s interval=%s",
		cfg.AssetKey, cfg.Env, cfg.ServerURL, cfg.Interval)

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
