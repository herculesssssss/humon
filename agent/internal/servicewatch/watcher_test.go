package servicewatch

import (
	"context"
	"testing"

	"github.com/herculesssssss/humon/agent/internal/config"
)

func TestMatchProcessesSeparatesColocatedJavaServices(t *testing.T) {
	procs := []procInfo{
		{
			pid:       101,
			lowerName: "java",
			lowerCmd:  "java -xmx1g -jar /data/ecp3-dev/arrangework/arrangework.jar --server.port=9087",
			rssMB:     512.5,
			cpuPct:    14.2,
			hasCPU:    true,
		},
		{
			pid:       102,
			lowerName: "java",
			lowerCmd:  "java -xmx2g -jar /data/ecp3-dev/wy-charge/wy-charge.jar --server.port=8092",
			rssMB:     920.0,
			cpuPct:    35.8,
			hasCPU:    true,
		},
		{
			pid:       103,
			lowerName: "nginx",
			lowerCmd:  "nginx: worker process",
			rssMB:     42.0,
			cpuPct:    1.1,
			hasCPU:    true,
		},
	}

	spec1, _ := config.ServiceSpec{Name: "arrangework", Port: 9087, Match: "/data/ecp3-dev/arrangework"}.Normalize()
	m1 := matchProcessesForService(spec1, procs, nil)
	if len(m1) != 1 || m1[0].pid != 101 {
		t.Fatalf("expected only pid 101 for arrangework, got %+v", m1)
	}

	// 未显式配置 match 时，仍应通过 /wy-charge/ 与 wy-charge.jar 精准命中 pid 102 而非全部 java
	spec2, _ := config.ServiceSpec{Name: "wy-charge", Port: 8092}.Normalize()
	m2 := matchProcessesForService(spec2, procs, nil)
	if len(m2) != 1 || m2[0].pid != 102 {
		t.Fatalf("expected only pid 102 for wy-charge, got %+v", m2)
	}

	spec3, _ := config.ServiceSpec{Name: "nginx", Port: 80, Runtime: "nginx"}.Normalize()
	m3 := matchProcessesForService(spec3, procs, nil)
	if len(m3) != 1 || m3[0].pid != 103 {
		t.Fatalf("expected only pid 103 for nginx, got %+v", m3)
	}
}

func TestWatcherCollectProducesNodeScopedServicePayload(t *testing.T) {
	w := NewWatcher()
	spec, _ := config.ServiceSpec{
		Name:    "arrangework",
		Port:    59991, // 未监听端口 -> 应判定 http.up=0
		Runtime: "java",
	}.Normalize()

	payloads := w.Collect(
		context.Background(),
		[]config.ServiceSpec{spec},
		"prod",
		"10.1.60.13",
		map[string]string{"zone": "az-a", "os": "linux"},
		15,
	)
	if len(payloads) != 1 {
		t.Fatalf("expected 1 payload, got %d", len(payloads))
	}
	p := payloads[0]
	if p.AssetKey != "prod:arrangework@10.1.60.13" {
		t.Fatalf("unexpected asset_key: %s", p.AssetKey)
	}
	if p.Target != "10.1.60.13:59991" || p.Category != "service" || p.Name != "arrangework" {
		t.Fatalf("unexpected metadata: target=%s category=%s name=%s", p.Target, p.Category, p.Name)
	}
	if p.Labels["service"] != "arrangework" || p.Labels["host"] != "10.1.60.13" || p.Labels["port"] != "59991" {
		t.Fatalf("unexpected labels: %+v", p.Labels)
	}

	vals := make(map[string]float64, len(p.Metrics))
	for _, m := range p.Metrics {
		vals[m.Name] = m.Value
	}
	if vals["http.up"] != 0.0 || vals["http.error.rate_pct"] != 100.0 {
		t.Fatalf("expected http.up=0 and error rate=100 for closed port, got %+v", vals)
	}
}
