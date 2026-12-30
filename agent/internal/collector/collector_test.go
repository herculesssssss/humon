package collector

import (
	"context"
	"testing"
)

func TestHostCollectorCollectsCoreMetrics(t *testing.T) {
	c := NewHostCollector("/")
	ctx := context.Background()

	first, err := c.Collect(ctx)
	if err != nil {
		t.Fatalf("first collect failed: %v", err)
	}
	byName := make(map[string]float64)
	for _, m := range first {
		byName[m.Name] = m.Value
	}
	for _, required := range []string{
		"infra.node.up",
		"infra.cpu.usage_pct",
		"infra.mem.usage_pct",
		"infra.disk.usage_pct",
		"infra.disk.usage_pct[/]",
		"infra.disk.used_gb[/]",
		"infra.disk.total_gb[/]",
	} {
		if _, ok := byName[required]; !ok {
			t.Errorf("expected metric %s to be collected, got %+v", required, byName)
		}
	}
	if byName["infra.node.up"] != 1 {
		t.Errorf("expected infra.node.up=1, got %v", byName["infra.node.up"])
	}

	// 自动发现模式也应至少采到根分区和聚合最高使用率
	autoCollector := NewHostCollector("")
	autoMetrics, err := autoCollector.Collect(ctx)
	if err != nil {
		t.Fatalf("auto-discover collect failed: %v", err)
	}
	autoByName := make(map[string]float64)
	for _, m := range autoMetrics {
		autoByName[m.Name] = m.Value
	}
	if _, ok := autoByName["infra.disk.usage_pct"]; !ok {
		t.Errorf("expected auto-discovered infra.disk.usage_pct, got %+v", autoByName)
	}

	// 验证关键进程存活监控（缺失进程应上报 0）
	procCollector := NewHostCollector("/", "nonexistent-humon-proc-xyz")
	procMetrics, err := procCollector.Collect(ctx)
	if err != nil {
		t.Fatalf("proc watch collect failed: %v", err)
	}
	procByName := make(map[string]float64)
	for _, m := range procMetrics {
		procByName[m.Name] = m.Value
	}
	if v, ok := procByName["infra.proc.up[nonexistent-humon-proc-xyz]"]; !ok || v != 0 {
		t.Errorf("expected missing watched proc to report 0, got %+v", procByName)
	}
	if v, ok := procByName["infra.proc.up"]; !ok || v != 0 {
		t.Errorf("expected aggregate infra.proc.up=0 when a watched proc is missing, got %+v", procByName)
	}

	// 第二次采集应包含相邻差值计算的网络吞吐指标
	second, err := c.Collect(ctx)
	if err != nil {
		t.Fatalf("second collect failed: %v", err)
	}
	secondNames := make(map[string]bool)
	for _, m := range second {
		secondNames[m.Name] = true
	}
	if !secondNames["infra.net.rx_kbps"] || !secondNames["infra.net.tx_kbps"] {
		t.Errorf("expected net rx/tx metrics on second sample, got %+v", secondNames)
	}
}
