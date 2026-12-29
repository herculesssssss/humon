package collector

import (
	"context"
	"math"
	"net"
	"runtime"
	"strings"
	"time"

	"github.com/shirou/gopsutil/v4/cpu"
	"github.com/shirou/gopsutil/v4/disk"
	"github.com/shirou/gopsutil/v4/load"
	"github.com/shirou/gopsutil/v4/mem"
	gnet "github.com/shirou/gopsutil/v4/net"
)

// MetricItem 与 Humon Server /api/ingest 契约保持一致。
type MetricItem struct {
	Name  string  `json:"name"`
	Value float64 `json:"value"`
	Unit  string  `json:"unit"`
}

// Payload 为每次 Push 上报的标准数据包。
type Payload struct {
	AssetKey        string            `json:"asset_key"`
	Name            string            `json:"name"`
	Env             string            `json:"env"`
	Category        string            `json:"category"`
	AssetType       string            `json:"asset_type"`
	Target          string            `json:"target"`
	Labels          map[string]string `json:"labels"`
	IntervalSeconds int               `json:"interval_seconds"`
	CollectedAt     string            `json:"collected_at"`
	Metrics         []MetricItem      `json:"metrics"`
}

// HostCollector 采集宿主机 CPU/内存/磁盘/网络/负载指标。
type HostCollector struct {
	diskPath  string
	prevNetTS time.Time
	prevRx    uint64
	prevTx    uint64
}

func NewHostCollector(diskPath string) *HostCollector {
	if diskPath == "" {
		diskPath = "/"
	}
	return &HostCollector{diskPath: diskPath}
}

func round2(v float64) float64 {
	if math.IsNaN(v) || math.IsInf(v, 0) {
		return 0
	}
	return math.Round(v*100) / 100
}

func isIgnoredNic(name string) bool {
	lower := strings.ToLower(name)
	for _, prefix := range []string{"lo", "veth", "docker", "br-", "virbr", "utun", "awdl", "llw", "bridge"} {
		if lower == prefix || strings.HasPrefix(lower, prefix) {
			return true
		}
	}
	return false
}

// DetectPrimaryIP 尝试获取首个非回环 IPv4 地址作为默认 target。
func DetectPrimaryIP() string {
	addrs, err := net.InterfaceAddrs()
	if err != nil {
		return ""
	}
	for _, addr := range addrs {
		ipNet, ok := addr.(*net.IPNet)
		if !ok || ipNet.IP.IsLoopback() {
			continue
		}
		if v4 := ipNet.IP.To4(); v4 != nil {
			return v4.String()
		}
	}
	return ""
}

// Collect 采集当前宿主机核心指标。
func (c *HostCollector) Collect(ctx context.Context) ([]MetricItem, error) {
	now := time.Now().UTC()
	metrics := []MetricItem{
		{Name: "infra.node.up", Value: 1, Unit: ""},
	}

	if cpuPcts, err := cpu.PercentWithContext(ctx, 200*time.Millisecond, false); err == nil && len(cpuPcts) > 0 {
		metrics = append(metrics, MetricItem{
			Name:  "infra.cpu.usage_pct",
			Value: round2(cpuPcts[0]),
			Unit:  "%",
		})
	}

	if vm, err := mem.VirtualMemoryWithContext(ctx); err == nil && vm != nil {
		metrics = append(metrics, MetricItem{
			Name:  "infra.mem.usage_pct",
			Value: round2(vm.UsedPercent),
			Unit:  "%",
		})
	}

	if du, err := disk.UsageWithContext(ctx, c.diskPath); err == nil && du != nil {
		metrics = append(metrics, MetricItem{
			Name:  "infra.disk.usage_pct",
			Value: round2(du.UsedPercent),
			Unit:  "%",
		})
	}

	if avg, err := load.AvgWithContext(ctx); err == nil && avg != nil {
		metrics = append(metrics, MetricItem{
			Name:  "infra.load.1m",
			Value: round2(avg.Load1),
			Unit:  "",
		})
	}

	if ioStats, err := gnet.IOCountersWithContext(ctx, true); err == nil {
		var rxTotal, txTotal uint64
		for _, stat := range ioStats {
			if isIgnoredNic(stat.Name) {
				continue
			}
			rxTotal += stat.BytesRecv
			txTotal += stat.BytesSent
		}
		if !c.prevNetTS.IsZero() {
			dt := now.Sub(c.prevNetTS).Seconds()
			if dt > 0 && rxTotal >= c.prevRx && txTotal >= c.prevTx {
				rxKbps := float64(rxTotal-c.prevRx) * 8.0 / dt / 1000.0
				txKbps := float64(txTotal-c.prevTx) * 8.0 / dt / 1000.0
				metrics = append(metrics,
					MetricItem{Name: "infra.net.rx_kbps", Value: round2(rxKbps), Unit: "kbps"},
					MetricItem{Name: "infra.net.tx_kbps", Value: round2(txKbps), Unit: "kbps"},
				)
			}
		}
		c.prevNetTS = now
		c.prevRx = rxTotal
		c.prevTx = txTotal
	}

	return metrics, nil
}

// DefaultLabels 返回附加的系统架构与操作系统标签。
func DefaultLabels(userLabels map[string]string) map[string]string {
	merged := map[string]string{
		"os":   runtime.GOOS,
		"arch": runtime.GOARCH,
	}
	for k, v := range userLabels {
		merged[k] = v
	}
	return merged
}
