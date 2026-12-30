package collector

import (
	"context"
	"fmt"
	"math"
	"net"
	"os"
	"runtime"
	"sort"
	"strings"
	"time"

	"github.com/shirou/gopsutil/v4/cpu"
	"github.com/shirou/gopsutil/v4/disk"
	"github.com/shirou/gopsutil/v4/load"
	"github.com/shirou/gopsutil/v4/mem"
	gnet "github.com/shirou/gopsutil/v4/net"
	"github.com/shirou/gopsutil/v4/process"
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
	AgentVersion    string            `json:"agent_version,omitempty"`
	IntervalSeconds int               `json:"interval_seconds"`
	CollectedAt     string            `json:"collected_at"`
	Metrics         []MetricItem      `json:"metrics"`
}

// HostCollector 采集宿主机 CPU/内存/磁盘/Inode/IO/进程/网络/负载指标。
type HostCollector struct {
	diskPaths   []string
	watchProcs  []string
	prevNetTS   time.Time
	prevRx      uint64
	prevTx      uint64
	prevDiskTS  time.Time
	prevDiskOps uint64
	prevDiskIO  map[string]uint64
}

func NewHostCollector(diskPathSpec string, watchProcs ...string) *HostCollector {
	var paths []string
	for _, raw := range strings.Split(diskPathSpec, ",") {
		p := strings.TrimSpace(raw)
		if p != "" && strings.ToLower(p) != "auto" {
			paths = append(paths, p)
		}
	}
	var procs []string
	for _, raw := range watchProcs {
		p := strings.TrimSpace(raw)
		if p != "" {
			procs = append(procs, p)
		}
	}
	return &HostCollector{
		diskPaths:  paths,
		watchProcs: procs,
		prevDiskIO: make(map[string]uint64),
	}
}

var ignoredFSTypes = map[string]bool{
	"tmpfs": true, "devtmpfs": true, "overlay": true, "squashfs": true,
	"proc": true, "sysfs": true, "cgroup": true, "cgroup2": true,
	"autofs": true, "ramfs": true, "devfs": true, "tracefs": true,
	"debugfs": true, "pstore": true, "mqueue": true, "hugetlbfs": true,
	"fusectl": true, "securityfs": true, "configfs": true, "rpc_pipefs": true,
	"nsfs": true, "efivarfs": true, "iso9660": true, "udf": true, "binfmt_misc": true,
}

var ignoredMountPrefixes = []string{
	"/proc", "/sys", "/dev", "/run", "/boot", "/snap",
	"/var/lib/docker", "/var/lib/containerd", "/var/lib/kubelet",
	"/System/Volumes", "/private/var/vm",
}

func isIgnoredMount(mountpoint, fstype string) bool {
	if mountpoint == "" || ignoredFSTypes[strings.ToLower(fstype)] {
		return true
	}
	if mountpoint == "/" {
		return false
	}
	for _, prefix := range ignoredMountPrefixes {
		if mountpoint == prefix || strings.HasPrefix(mountpoint, prefix+"/") {
			return true
		}
	}
	return false
}

// discoverMountpoints 自动发现系统盘与全部真实数据盘挂载点（按块设备去重）。
func (c *HostCollector) discoverMountpoints(ctx context.Context) []string {
	if len(c.diskPaths) > 0 {
		return c.diskPaths
	}
	parts, err := disk.PartitionsWithContext(ctx, false)
	if err != nil || len(parts) == 0 {
		return []string{"/"}
	}
	filtered := make([]disk.PartitionStat, 0, len(parts))
	for _, p := range parts {
		if isIgnoredMount(p.Mountpoint, p.Fstype) {
			continue
		}
		filtered = append(filtered, p)
	}
	if len(filtered) == 0 {
		return []string{"/"}
	}
	sort.Slice(filtered, func(i, j int) bool {
		if filtered[i].Mountpoint == "/" {
			return true
		}
		if filtered[j].Mountpoint == "/" {
			return false
		}
		if len(filtered[i].Mountpoint) != len(filtered[j].Mountpoint) {
			return len(filtered[i].Mountpoint) < len(filtered[j].Mountpoint)
		}
		return filtered[i].Mountpoint < filtered[j].Mountpoint
	})

	seenDev := make(map[string]bool)
	seenMount := make(map[string]bool)
	mounts := make([]string, 0, len(filtered))
	for _, p := range filtered {
		if seenMount[p.Mountpoint] {
			continue
		}
		if p.Device != "" && seenDev[p.Device] {
			continue
		}
		seenMount[p.Mountpoint] = true
		if p.Device != "" {
			seenDev[p.Device] = true
		}
		mounts = append(mounts, p.Mountpoint)
	}
	if len(mounts) == 0 {
		return []string{"/"}
	}
	return mounts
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

	mounts := c.discoverMountpoints(ctx)
	const bytesPerGB = float64(1024 * 1024 * 1024)
	maxDiskPct := -1.0
	maxInodePct := -1.0
	for _, mount := range mounts {
		du, err := disk.UsageWithContext(ctx, mount)
		if err != nil || du == nil || du.Total == 0 {
			continue
		}
		pct := round2(du.UsedPercent)
		if pct > maxDiskPct {
			maxDiskPct = pct
		}
		metrics = append(metrics,
			MetricItem{Name: fmt.Sprintf("infra.disk.usage_pct[%s]", mount), Value: pct, Unit: "%"},
			MetricItem{Name: fmt.Sprintf("infra.disk.used_gb[%s]", mount), Value: round2(float64(du.Used) / bytesPerGB), Unit: "GB"},
			MetricItem{Name: fmt.Sprintf("infra.disk.total_gb[%s]", mount), Value: round2(float64(du.Total) / bytesPerGB), Unit: "GB"},
		)
		if du.InodesTotal > 0 {
			inodePct := round2(du.InodesUsedPercent)
			if inodePct > maxInodePct {
				maxInodePct = inodePct
			}
			metrics = append(metrics, MetricItem{
				Name:  fmt.Sprintf("infra.disk.inode_pct[%s]", mount),
				Value: inodePct,
				Unit:  "%",
			})
		}
	}
	if maxDiskPct >= 0 {
		metrics = append(metrics, MetricItem{
			Name:  "infra.disk.usage_pct",
			Value: maxDiskPct,
			Unit:  "%",
		})
	}
	if maxInodePct >= 0 {
		metrics = append(metrics, MetricItem{
			Name:  "infra.disk.inode_pct",
			Value: maxInodePct,
			Unit:  "%",
		})
	}

	// 磁盘 IO util% 与 IOPS（Linux 下读取纯文本 /proc/diskstats，避免 macOS purego IOKit 兼容性崩溃）
	if runtime.GOOS == "linux" {
		if diskIOs, err := disk.IOCountersWithContext(ctx); err == nil && len(diskIOs) > 0 {
			var totalOps uint64
			curIO := make(map[string]uint64, len(diskIOs))
			for dev, st := range diskIOs {
				lower := strings.ToLower(dev)
				if strings.HasPrefix(lower, "loop") || strings.HasPrefix(lower, "ram") {
					continue
				}
				totalOps += st.ReadCount + st.WriteCount
				curIO[dev] = st.IoTime
			}
			if !c.prevDiskTS.IsZero() {
				dtSec := now.Sub(c.prevDiskTS).Seconds()
				if dtSec > 0 {
					if totalOps >= c.prevDiskOps {
						iops := float64(totalOps-c.prevDiskOps) / dtSec
						metrics = append(metrics, MetricItem{Name: "infra.disk.iops", Value: round2(iops), Unit: "/s"})
					}
					maxUtil := -1.0
					for dev, ioMs := range curIO {
						if prevMs, ok := c.prevDiskIO[dev]; ok && ioMs >= prevMs {
							util := (float64(ioMs-prevMs) / (dtSec * 1000.0)) * 100.0
							if util > 100 {
								util = 100
							}
							if util > maxUtil {
								maxUtil = util
							}
						}
					}
					if maxUtil >= 0 {
						metrics = append(metrics, MetricItem{Name: "infra.disk.io_util_pct", Value: round2(maxUtil), Unit: "%"})
					}
				}
			}
			c.prevDiskTS = now
			c.prevDiskOps = totalOps
			c.prevDiskIO = curIO
		}
	}

	// 关键进程存活监控：支持纯进程名（nginx）或 alias=cmdline_keyword（wy-charge=/data/ecp3-dev/wy-charge），自动排除 Agent 自身进程
	if len(c.watchProcs) > 0 {
		type procSpec struct {
			alias  string
			needle string
		}
		specs := make([]procSpec, 0, len(c.watchProcs))
		for _, raw := range c.watchProcs {
			alias := raw
			needle := raw
			if idx := strings.Index(raw, "="); idx > 0 {
				left := strings.TrimSpace(raw[:idx])
				right := strings.TrimSpace(raw[idx+1:])
				if left != "" && right != "" {
					alias = left
					needle = right
				}
			}
			specs = append(specs, procSpec{alias: alias, needle: strings.ToLower(needle)})
		}

		selfPID := int32(os.Getpid())
		procCounts := make(map[string]int, len(specs))
		if procs, err := process.ProcessesWithContext(ctx); err == nil {
			for _, p := range procs {
				if p.Pid == selfPID {
					continue
				}
				pName, _ := p.NameWithContext(ctx)
				pCmd, _ := p.CmdlineWithContext(ctx)
				lowerName := strings.ToLower(pName)
				lowerCmd := strings.ToLower(pCmd)
				for _, sp := range specs {
					if lowerName == sp.needle || strings.Contains(lowerName, sp.needle) || strings.Contains(lowerCmd, sp.needle) {
						procCounts[sp.alias]++
					}
				}
			}
		}
		allUp := 1.0
		for _, sp := range specs {
			cnt := procCounts[sp.alias]
			upVal := 0.0
			if cnt > 0 {
				upVal = 1.0
			} else {
				allUp = 0.0
			}
			metrics = append(metrics,
				MetricItem{Name: fmt.Sprintf("infra.proc.up[%s]", sp.alias), Value: upVal, Unit: ""},
				MetricItem{Name: fmt.Sprintf("infra.proc.count[%s]", sp.alias), Value: float64(cnt), Unit: ""},
			)
		}
		metrics = append(metrics, MetricItem{Name: "infra.proc.up", Value: allUp, Unit: ""})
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
