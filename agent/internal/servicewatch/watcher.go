package servicewatch

import (
	"context"
	"fmt"
	"math"
	"net"
	"net/http"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/herculesssssss/humon/agent/internal/collector"
	"github.com/herculesssssss/humon/agent/internal/config"
	gnet "github.com/shirou/gopsutil/v4/net"
	"github.com/shirou/gopsutil/v4/process"
)

type probeSample struct {
	ok        bool
	latencyMs float64
}

type cpuSnapshot struct {
	totalSec float64
	at       time.Time
}

type procInfo struct {
	pid       int32
	lowerName string
	lowerCmd  string
	rssMB     float64
	cpuPct    float64
	hasCPU    bool
	proc      *process.Process
}

// Watcher 负责对本机配置的服务清单执行端口/HTTP 存活探测与单进程 CPU/内存采集。
type Watcher struct {
	mu          sync.Mutex
	httpClient  *http.Client
	windows     map[string][]probeSample
	prevCPU     map[int32]cpuSnapshot
	windowLimit int
}

func NewWatcher() *Watcher {
	return &Watcher{
		httpClient: &http.Client{
			Timeout: 3 * time.Second,
			CheckRedirect: func(_ *http.Request, via []*http.Request) error {
				if len(via) >= 3 {
					return http.ErrUseLastResponse
				}
				return nil
			},
		},
		windows:     make(map[string][]probeSample),
		prevCPU:     make(map[int32]cpuSnapshot),
		windowLimit: 20,
	}
}

func round2(v float64) float64 {
	if math.IsNaN(v) || math.IsInf(v, 0) {
		return 0
	}
	return math.Round(v*100) / 100
}

func (w *Watcher) snapshotProcesses(ctx context.Context, now time.Time) []procInfo {
	procs, err := process.ProcessesWithContext(ctx)
	if err != nil {
		return nil
	}
	selfPID := int32(os.Getpid())
	seenPIDs := make(map[int32]bool, len(procs))
	out := make([]procInfo, 0, len(procs))

	w.mu.Lock()
	defer w.mu.Unlock()

	for _, p := range procs {
		if p.Pid == selfPID {
			continue
		}
		seenPIDs[p.Pid] = true
		pName, _ := p.NameWithContext(ctx)
		pCmd, _ := p.CmdlineWithContext(ctx)

		var rssMB float64
		if memInfo, err := p.MemoryInfoWithContext(ctx); err == nil && memInfo != nil {
			rssMB = float64(memInfo.RSS) / (1024.0 * 1024.0)
		}

		var cpuPct float64
		hasCPU := false
		if times, err := p.TimesWithContext(ctx); err == nil && times != nil {
			total := times.User + times.System
			if prev, ok := w.prevCPU[p.Pid]; ok {
				dtSec := now.Sub(prev.at).Seconds()
				if dtSec > 0.2 && total >= prev.totalSec {
					cpuPct = ((total - prev.totalSec) / dtSec) * 100.0
					hasCPU = true
				}
			}
			w.prevCPU[p.Pid] = cpuSnapshot{totalSec: total, at: now}
		}

		out = append(out, procInfo{
			pid:       p.Pid,
			lowerName: strings.ToLower(pName),
			lowerCmd:  strings.ToLower(pCmd),
			rssMB:     rssMB,
			cpuPct:    cpuPct,
			hasCPU:    hasCPU,
			proc:      p,
		})
	}

	// 清理已退出 PID 的历史 CPU 快照
	for pid := range w.prevCPU {
		if !seenPIDs[pid] {
			delete(w.prevCPU, pid)
		}
	}
	return out
}

func hasExactPortFlag(lowerCmd, portStr string) bool {
	prefix := "server.port=" + portStr
	idx := strings.Index(lowerCmd, prefix)
	if idx < 0 {
		return false
	}
	end := idx + len(prefix)
	if end == len(lowerCmd) {
		return true
	}
	next := lowerCmd[end]
	return next < '0' || next > '9'
}

func snapshotListeningPIDs(ctx context.Context) map[uint32]map[int32]bool {
	portMap := make(map[uint32]map[int32]bool)
	subCtx, cancel := context.WithTimeout(ctx, 1500*time.Millisecond)
	defer cancel()
	conns, err := gnet.ConnectionsWithContext(subCtx, "tcp")
	if err != nil {
		return portMap
	}
	for _, c := range conns {
		if c.Status == "LISTEN" && c.Pid > 0 {
			if portMap[c.Laddr.Port] == nil {
				portMap[c.Laddr.Port] = make(map[int32]bool)
			}
			portMap[c.Laddr.Port][c.Pid] = true
		}
	}
	return portMap
}

func matchProcessesForService(spec config.ServiceSpec, procs []procInfo, listenPIDs map[uint32]map[int32]bool) []procInfo {
	var matched []procInfo
	// 1. 优先使用显式配置的命令行关键词（例如 match: /data/ecp3-dev/wy-charge）
	if spec.Match != "" {
		needle := strings.ToLower(spec.Match)
		for _, p := range procs {
			if strings.Contains(p.lowerCmd, needle) || p.lowerName == needle {
				matched = append(matched, p)
			}
		}
		return matched
	}

	// 2. 自动启发式匹配：精确进程名、路径段 /name/、name.jar 或词边界精确端口参数
	lowerName := strings.ToLower(spec.Name)
	portStr := strconv.Itoa(spec.Port)
	needles := []string{
		"/" + lowerName + "/",
		"/" + lowerName + ".",
		"/" + lowerName + " ",
		lowerName + ".jar",
	}
	for _, p := range procs {
		if p.lowerName == lowerName {
			matched = append(matched, p)
			continue
		}
		hit := hasExactPortFlag(p.lowerCmd, portStr)
		if !hit {
			for _, nd := range needles {
				if strings.Contains(p.lowerCmd, nd) {
					hit = true
					break
				}
			}
		}
		if !hit && strings.HasSuffix(p.lowerCmd, "/"+lowerName) {
			hit = true
		}
		if hit {
			matched = append(matched, p)
		}
	}
	if len(matched) > 0 {
		return matched
	}

	// 3. 兜底按全局 LISTEN 端口映射表反查 PID（O(1) 查找，不逐进程调 socket）
	if pids := listenPIDs[uint32(spec.Port)]; len(pids) > 0 {
		for _, p := range procs {
			if pids[p.pid] {
				matched = append(matched, p)
			}
		}
	}
	return matched
}

func (w *Watcher) probeEndpoint(ctx context.Context, spec config.ServiceSpec) (ok bool, latencyMs float64, statusCode int) {
	start := time.Now()
	if spec.HealthURL != "" {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, spec.HealthURL, nil)
		if err != nil {
			return false, 0, 0
		}
		resp, err := w.httpClient.Do(req)
		elapsed := float64(time.Since(start).Microseconds()) / 1000.0
		if err != nil {
			return false, round2(elapsed), 0
		}
		_ = resp.Body.Close()
		return resp.StatusCode >= 200 && resp.StatusCode < 400, round2(elapsed), resp.StatusCode
	}

	addr := net.JoinHostPort(spec.Host, strconv.Itoa(spec.Port))
	dialer := net.Dialer{Timeout: 2 * time.Second}
	conn, err := dialer.DialContext(ctx, "tcp", addr)
	elapsed := float64(time.Since(start).Microseconds()) / 1000.0
	if err != nil {
		return false, round2(elapsed), 0
	}
	_ = conn.Close()
	return true, round2(elapsed), 0
}

func (w *Watcher) recordWindow(key string, ok bool, latencyMs float64) (p95Ms float64, errRatePct float64) {
	w.mu.Lock()
	defer w.mu.Unlock()

	win := append(w.windows[key], probeSample{ok: ok, latencyMs: latencyMs})
	if len(win) > w.windowLimit {
		win = win[len(win)-w.windowLimit:]
	}
	w.windows[key] = win

	failures := 0
	latencies := make([]float64, 0, len(win))
	for _, s := range win {
		if !s.ok {
			failures++
		}
		if s.latencyMs > 0 {
			latencies = append(latencies, s.latencyMs)
		}
	}
	errRatePct = round2(float64(failures) * 100.0 / float64(len(win)))
	if len(latencies) > 0 {
		sort.Float64s(latencies)
		idx := int(math.Ceil(0.95*float64(len(latencies)))) - 1
		if idx < 0 {
			idx = 0
		}
		if idx >= len(latencies) {
			idx = len(latencies) - 1
		}
		p95Ms = round2(latencies[idx])
	}
	return p95Ms, errRatePct
}

// Collect 批量采集本机全部已配置服务实例的端口可用性、响应延迟以及对应进程 CPU/内存。
func (w *Watcher) Collect(
	ctx context.Context,
	specs []config.ServiceSpec,
	env string,
	hostIP string,
	hostLabels map[string]string,
	intervalSeconds int,
) []collector.Payload {
	if len(specs) == 0 {
		return nil
	}

	now := time.Now().UTC()
	procs := w.snapshotProcesses(ctx, now)
	var listenPIDs map[uint32]map[int32]bool
	listenScanned := false
	payloads := make([]collector.Payload, 0, len(specs))

	for _, spec := range specs {
		assetKey := config.BuildServiceAssetKey(env, spec.Name, hostIP)
		up, latMs, statusCode := w.probeEndpoint(ctx, spec)
		p95Ms, errRate := w.recordWindow(assetKey, up, latMs)

		upVal := 0.0
		if up {
			upVal = 1.0
		}
		metrics := []collector.MetricItem{
			{Name: "http.up", Value: upVal, Unit: ""},
			{Name: "http.latency.p95_ms", Value: p95Ms, Unit: "ms"},
			{Name: "http.error.rate_pct", Value: errRate, Unit: "%"},
		}
		if statusCode > 0 {
			metrics = append(metrics, collector.MetricItem{
				Name:  "http.status_code",
				Value: float64(statusCode),
				Unit:  "",
			})
		}

		matchedProcs := matchProcessesForService(spec, procs, listenPIDs)
		// 仅在端口在线且未通过命令行命中时，才按需执行一次全局 LISTEN 端口表扫描
		if len(matchedProcs) == 0 && up && !listenScanned && spec.Match == "" {
			listenScanned = true
			listenPIDs = snapshotListeningPIDs(ctx)
			matchedProcs = matchProcessesForService(spec, procs, listenPIDs)
		}
		if len(matchedProcs) > 0 {
			var totalRSS float64
			var totalCPU float64
			anyCPU := false
			for _, p := range matchedProcs {
				totalRSS += p.rssMB
				if p.hasCPU {
					totalCPU += p.cpuPct
					anyCPU = true
				}
			}
			metrics = append(metrics,
				collector.MetricItem{Name: "service.proc.up", Value: 1.0, Unit: ""},
				collector.MetricItem{Name: "service.proc.mem_mb", Value: round2(totalRSS), Unit: "MB"},
			)
			if anyCPU {
				metrics = append(metrics, collector.MetricItem{
					Name:  "service.proc.cpu_pct",
					Value: round2(totalCPU),
					Unit:  "%",
				})
			}
		} else {
			metrics = append(metrics, collector.MetricItem{Name: "service.proc.up", Value: 0.0, Unit: ""})
		}

		labels := make(map[string]string, len(hostLabels)+4)
		for k, v := range hostLabels {
			if k == "role" || k == "os" || k == "arch" {
				continue
			}
			labels[k] = v
		}
		labels["service"] = spec.Name
		labels["host"] = hostIP
		labels["port"] = strconv.Itoa(spec.Port)
		labels["runtime"] = spec.Runtime

		payloads = append(payloads, collector.Payload{
			AssetKey:        assetKey,
			Name:            spec.Name,
			Env:             env,
			Category:        "service",
			AssetType:       spec.Runtime,
			Target:          fmt.Sprintf("%s:%d", hostIP, spec.Port),
			Labels:          labels,
			AgentVersion:    config.Version,
			IntervalSeconds: intervalSeconds,
			CollectedAt:     now.Format(time.RFC3339),
			Metrics:         metrics,
		})
	}

	return payloads
}
