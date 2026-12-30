import { Locale } from "../i18n/messages";

export interface MetricMeta {
  name: string;
  zh: string;
  en: string;
  unit: string;
  category: "infra" | "db" | "service";
  threshold?: number;
}

export const METRIC_CATALOG: MetricMeta[] = [
  { name: "infra.cpu.usage_pct", zh: "CPU 使用率", en: "CPU Usage", unit: "%", category: "infra", threshold: 85 },
  { name: "infra.mem.usage_pct", zh: "内存使用率", en: "Memory Usage", unit: "%", category: "infra", threshold: 85 },
  { name: "infra.disk.usage_pct", zh: "磁盘使用率", en: "Disk Usage", unit: "%", category: "infra", threshold: 85 },
  { name: "infra.disk.inode_pct", zh: "磁盘 Inode 占比", en: "Disk Inode %", unit: "%", category: "infra", threshold: 85 },
  { name: "infra.disk.io_util_pct", zh: "磁盘 IO 利用率", en: "Disk IO Util", unit: "%", category: "infra", threshold: 90 },
  { name: "infra.disk.iops", zh: "磁盘 IOPS", en: "Disk IOPS", unit: "/s", category: "infra" },
  { name: "infra.proc.up", zh: "关键进程存活", en: "Watched Procs Up", unit: "", category: "infra" },
  { name: "infra.load.1m", zh: "1 分钟平均负载", en: "Load Average (1m)", unit: "", category: "infra" },
  { name: "infra.net.rx_kbps", zh: "网络入流量", en: "Network RX", unit: "KB/s", category: "infra" },
  { name: "infra.net.tx_kbps", zh: "网络出流量", en: "Network TX", unit: "KB/s", category: "infra" },
  { name: "infra.node.up", zh: "节点在线状态", en: "Node Up", unit: "", category: "infra" },
  { name: "db.connections.usage_pct", zh: "数据库连接占比", en: "DB Connections %", unit: "%", category: "db", threshold: 85 },
  { name: "db.connections.active", zh: "活跃连接数", en: "Active Connections", unit: "", category: "db" },
  { name: "db.threads.running", zh: "运行线程数", en: "Running Threads", unit: "", category: "db" },
  { name: "db.qps", zh: "数据库 QPS", en: "Queries / sec", unit: "/s", category: "db" },
  { name: "db.tps", zh: "数据库 TPS", en: "Transactions / sec", unit: "/s", category: "db" },
  { name: "db.slow_queries.rate", zh: "慢查询速率", en: "Slow Queries", unit: "/m", category: "db" },
  { name: "db.locks.waiting", zh: "行锁等待数", en: "Row Lock Waits", unit: "", category: "db", threshold: 5 },
  { name: "db.locks.wait_avg_ms", zh: "平均等锁耗时", en: "Avg Lock Wait", unit: "ms", category: "db" },
  { name: "db.deadlocks.rate", zh: "死锁速率", en: "Deadlocks", unit: "/m", category: "db" },
  { name: "db.replication.lag_s", zh: "主从复制延迟", en: "Replication Lag", unit: "s", category: "db", threshold: 5 },
  { name: "db.replication.io_running", zh: "主从 IO 线程状态", en: "Replication IO Thread", unit: "", category: "db" },
  { name: "db.replication.sql_running", zh: "主从 SQL 线程状态", en: "Replication SQL Thread", unit: "", category: "db" },
  { name: "db.cache.hit_pct", zh: "缓存命中率", en: "Cache Hit Ratio", unit: "%", category: "db" },
  { name: "db.mem.usage_pct", zh: "内存使用率", en: "Memory Usage", unit: "%", category: "db", threshold: 85 },
  { name: "db.mem.frag_ratio", zh: "内存碎片率", en: "Memory Frag Ratio", unit: "", category: "db" },
  { name: "db.blocked_clients", zh: "阻塞客户端数", en: "Blocked Clients", unit: "", category: "db" },
  { name: "db.up", zh: "数据库在线状态", en: "Database Up", unit: "", category: "db" },
  { name: "http.latency.p95_ms", zh: "接口 P95 延迟", en: "HTTP P95 Latency", unit: "ms", category: "service", threshold: 250 },
  { name: "http.latency.p50_ms", zh: "接口 P50 延迟", en: "HTTP P50 Latency", unit: "ms", category: "service" },
  { name: "http.error.rate_pct", zh: "接口错误率", en: "HTTP Error Rate", unit: "%", category: "service", threshold: 5 },
  { name: "http.req.rate", zh: "请求速率", en: "Request Rate", unit: "/s", category: "service" },
  { name: "http.status_code", zh: "HTTP 状态码", en: "HTTP Status", unit: "", category: "service" },
  { name: "http.ssl.expiry_days", zh: "SSL 证书剩余天数", en: "SSL Expiry (days)", unit: "d", category: "service", threshold: 15 },
  { name: "jvm.heap.usage_pct", zh: "JVM 堆内存占比", en: "JVM Heap Usage", unit: "%", category: "service", threshold: 85 },
  { name: "jvm.gc.pause_ms", zh: "JVM GC 暂停耗时", en: "JVM GC Pause", unit: "ms", category: "service" },
  { name: "jvm.threads.live", zh: "JVM 活跃线程", en: "JVM Live Threads", unit: "", category: "service" },
  { name: "http.up", zh: "接口存活状态", en: "Service Up", unit: "", category: "service" },
  { name: "service.proc.up", zh: "服务进程状态", en: "Process Up", unit: "", category: "service" },
  { name: "service.proc.cpu_pct", zh: "进程 CPU", en: "Process CPU", unit: "%", category: "service", threshold: 85 },
  { name: "service.proc.mem_mb", zh: "进程内存", en: "Process Memory", unit: "MB", category: "service" },
  { name: "service.restarts.1h", zh: "1 小时重启次数", en: "Restarts (1h)", unit: "", category: "service" },
];

const METRIC_MAP: Record<string, MetricMeta> = Object.fromEntries(
  METRIC_CATALOG.map((m) => [m.name, m])
);

export function getMetricMeta(name: string): MetricMeta | undefined {
  return METRIC_MAP[name];
}

export function getMetricLabel(name: string, locale: Locale): string {
  const meta = METRIC_MAP[name];
  if (meta) return locale === "zh" ? meta.zh : meta.en;
  const mountMatch = /^infra\.disk\.usage_pct\[(.+)\]$/.exec(name);
  if (mountMatch) {
    const mount = mountMatch[1];
    return locale === "zh" ? `磁盘使用率 (${mount})` : `Disk Usage (${mount})`;
  }
  const procMatch = /^infra\.proc\.up\[(.+)\]$/.exec(name);
  if (procMatch) {
    const proc = procMatch[1];
    return locale === "zh" ? `进程存活 (${proc})` : `Process Up (${proc})`;
  }
  return name;
}

export interface DiskPartitionInfo {
  mount: string;
  role: "system" | "data";
  usagePct: number;
  usedGb?: number;
  totalGb?: number;
  inodePct?: number;
}

export interface WatchedProcessInfo {
  name: string;
  up: boolean;
  count?: number;
}

const DISK_MOUNT_METRIC_RE = /^infra\.disk\.(usage_pct|used_gb|total_gb|inode_pct)\[(.+)\]$/;
const PROC_ITEM_METRIC_RE = /^infra\.proc\.(up|count)\[(.+)\]$/;

export function isPerMountDiskMetric(name: string): boolean {
  return DISK_MOUNT_METRIC_RE.test(name);
}

export function isPerProcMetric(name: string): boolean {
  return PROC_ITEM_METRIC_RE.test(name);
}

export function parseWatchedProcesses(
  metrics: Record<string, { value: number }> | undefined
): WatchedProcessInfo[] {
  if (!metrics) return [];
  const items: WatchedProcessInfo[] = [];
  for (const [name, snap] of Object.entries(metrics)) {
    const match = /^infra\.proc\.up\[(.+)\]$/.exec(name);
    if (!match) continue;
    const procName = match[1];
    items.push({
      name: procName,
      up: snap.value >= 1,
      count: metrics[`infra.proc.count[${procName}]`]?.value,
    });
  }
  return items.sort((a, b) => a.name.localeCompare(b.name));
}

export function parseDiskPartitions(
  metrics: Record<string, { value: number }> | undefined
): DiskPartitionInfo[] {
  if (!metrics) return [];
  const items: DiskPartitionInfo[] = [];
  for (const [name, snap] of Object.entries(metrics)) {
    const match = /^infra\.disk\.usage_pct\[(.+)\]$/.exec(name);
    if (!match) continue;
    const mount = match[1];
    const isSystem = mount === "/" || /^c:\\?$/i.test(mount);
    items.push({
      mount,
      role: isSystem ? "system" : "data",
      usagePct: snap.value,
      usedGb: metrics[`infra.disk.used_gb[${mount}]`]?.value,
      totalGb: metrics[`infra.disk.total_gb[${mount}]`]?.value,
      inodePct: metrics[`infra.disk.inode_pct[${mount}]`]?.value,
    });
  }
  return items.sort((a, b) => {
    if (a.role !== b.role) return a.role === "system" ? -1 : 1;
    return a.mount.localeCompare(b.mount);
  });
}

export function formatDiskCapacity(usedGb?: number, totalGb?: number): string {
  if (totalGb === undefined || Number.isNaN(totalGb)) return "—";
  const fmtSize = (gb: number) =>
    gb >= 1024 ? `${(gb / 1024).toFixed(2)} TB` : `${gb >= 100 ? gb.toFixed(0) : gb.toFixed(1)} GB`;
  if (usedGb === undefined || Number.isNaN(usedGb)) return fmtSize(totalGb);
  return `${fmtSize(usedGb)} / ${fmtSize(totalGb)}`;
}

export function formatMetricValue(value: number | undefined, unit = "", digits?: number): string {
  if (value === undefined || Number.isNaN(value)) return "—";
  const d = digits ?? (Math.abs(value) >= 100 ? 0 : 1);
  const formatted = value.toFixed(d);
  if (!unit) return formatted;
  return unit === "%" ? `${formatted}%` : `${formatted} ${unit}`;
}

export interface SeriesStats {
  last?: number;
  avg?: number;
  max?: number;
  min?: number;
}

export function computeStats(values: Array<number | undefined | null>): SeriesStats {
  const nums = values.filter((v): v is number => typeof v === "number" && !Number.isNaN(v));
  if (nums.length === 0) return {};
  let sum = 0;
  let min = nums[0];
  let max = nums[0];
  for (const n of nums) {
    sum += n;
    if (n < min) min = n;
    if (n > max) max = n;
  }
  return {
    last: nums[nums.length - 1],
    avg: sum / nums.length,
    max,
    min,
  };
}

export function formatRelativeHeartbeat(
  iso: string | null,
  locale: Locale,
  timeoutSeconds = 60
): { text: string; stale: boolean } {
  if (!iso) {
    return { text: locale === "zh" ? "无心跳" : "No heartbeat", stale: true };
  }
  const ts = new Date(iso).getTime();
  if (Number.isNaN(ts)) return { text: "—", stale: false };
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  const stale = diffSec > Math.max(30, timeoutSeconds);

  if (diffSec < 60) {
    return {
      text: locale === "zh" ? `${diffSec}s 前` : `${diffSec}s ago`,
      stale,
    };
  }
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) {
    return {
      text: locale === "zh" ? `${mins}m 前` : `${mins}m ago`,
      stale,
    };
  }
  const hrs = Math.floor(mins / 60);
  return {
    text: locale === "zh" ? `${hrs}h 前` : `${hrs}h ago`,
    stale,
  };
}

/** 计算规整的右侧错误率刻度，避免 Recharts 自动取整出 2% 这类不均匀刻度。 */
export function buildPercentAxis(values: Array<number | undefined>): {
  domain: [number, number];
  ticks: number[];
} {
  const maxVal = values.reduce<number>(
    (acc, v) => (typeof v === "number" && !Number.isNaN(v) ? Math.max(acc, v) : acc),
    0
  );
  if (maxVal <= 5) {
    return { domain: [0, 5], ticks: [0, 1, 2, 3, 4, 5] };
  }
  if (maxVal <= 10) {
    return { domain: [0, 10], ticks: [0, 2, 4, 6, 8, 10] };
  }
  const step = Math.ceil(maxVal / 4 / 5) * 5;
  const top = step * 4;
  return { domain: [0, top], ticks: [0, step, step * 2, step * 3, top] };
}
