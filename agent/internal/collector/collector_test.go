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
	for _, required := range []string{"infra.node.up", "infra.cpu.usage_pct", "infra.mem.usage_pct", "infra.disk.usage_pct"} {
		if _, ok := byName[required]; !ok {
			t.Errorf("expected metric %s to be collected, got %+v", required, byName)
		}
	}
	if byName["infra.node.up"] != 1 {
		t.Errorf("expected infra.node.up=1, got %v", byName["infra.node.up"])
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
