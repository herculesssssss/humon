import React, { useEffect, useState } from "react";
import { RotateCcw, Terminal, Trash2, X, Zap } from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, AssetDetail, StatusThresholds } from "../api/client";
import { useI18n } from "../i18n/I18nContext";
import {
  computeStats,
  formatDiskCapacity,
  formatMetricValue,
  formatRelativeHeartbeat,
  getMetricLabel,
  getMetricMeta,
  isPerMountDiskMetric,
  isPerProcMetric,
  parseDiskPartitions,
  parseWatchedProcesses,
} from "../utils/metricsMeta";
import { ServiceLogsPanel } from "./ServiceLogsPanel";
import { MiniBar, StatusBadge } from "./StatusBadge";

interface AssetDrawerProps {
  assetId: number | null;
  timeRange: string;
  collectorMode: string;
  statusThresholds: StatusThresholds;
  activeLabel?: string;
  onToggleLabel?: (label: string) => void;
  onClose: () => void;
  onMutated?: () => void;
}

const CHART_COLORS = ["#111111", "#16a34a", "#644fc1", "#d97706"];

const TOOLTIP_STYLE: React.CSSProperties = {
  backgroundColor: "#1c1c1c",
  border: "1px solid #2e2e2e",
  borderRadius: "6px",
  color: "#ffffff",
  fontSize: "12px",
  lineHeight: 1.35,
  padding: "4px 8px",
};

function formatShortTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const AssetDrawer: React.FC<AssetDrawerProps> = ({
  assetId,
  timeRange,
  collectorMode,
  statusThresholds,
  activeLabel = "",
  onToggleLabel,
  onClose,
  onMutated,
}) => {
  const { locale, t } = useI18n();
  const [detail, setDetail] = useState<AssetDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [simBusy, setSimBusy] = useState(false);
  const [hoveredMetric, setHoveredMetric] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"metrics" | "logs">("metrics");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [resizing, setResizing] = useState(false);
  const [drawerWidth, setDrawerWidth] = useState<number>(() => {
    if (typeof window === "undefined") return 720;
    const saved = Number(localStorage.getItem("humon.drawerWidth"));
    return Number.isFinite(saved) && saved >= 520 ? saved : 720;
  });

  // 切到「服务日志」时若当前宽度偏窄，自动适当向左拓宽以便阅读长日志
  const effectiveWidth =
    activeTab === "logs" ? Math.max(drawerWidth, 880) : drawerWidth;

  const startResize = (e: React.MouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    setResizing(true);
    const onMove = (ev: MouseEvent) => {
      const maxW = Math.max(520, window.innerWidth - 32);
      const next = Math.min(maxW, Math.max(520, window.innerWidth - ev.clientX));
      setDrawerWidth(next);
      try {
        localStorage.setItem("humon.drawerWidth", String(Math.round(next)));
      } catch {
        // ignore storage error
      }
    };
    const onUp = () => {
      setResizing(false);
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  };

  const load = async () => {
    if (assetId === null) return;
    setLoading(true);
    try {
      const data = await api.assetDetail(assetId, timeRange);
      setDetail(data);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setActiveTab("metrics");
    setConfirmDelete(false);
  }, [assetId]);

  useEffect(() => {
    if (assetId !== null) {
      load();
    } else {
      setDetail(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assetId, timeRange]);

  useEffect(() => {
    if (assetId === null) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handleKey);
    return () => document.removeEventListener("keydown", handleKey);
  }, [assetId, onClose]);

  if (assetId === null) return null;

  const ioRunning = detail?.metrics["db.replication.io_running"]?.value;
  const sqlRunning = detail?.metrics["db.replication.sql_running"]?.value;
  const repLag = detail?.metrics["db.replication.lag_s"]?.value;
  const hasReplication = Boolean(
    detail?.has_replication ||
      ioRunning !== undefined ||
      sqlRunning !== undefined ||
      repLag !== undefined
  );

  const primarySimMetric =
    detail?.category === "infra"
      ? { name: "infra.cpu.usage_pct", spike: 95.5 }
      : detail?.category === "db"
      ? hasReplication
        ? { name: "db.replication.lag_s", spike: 14.2 }
        : { name: "db.connections.usage_pct", spike: 92.5 }
      : { name: "http.error.rate_pct", spike: 12.8 };

  const handleSimulate = async (clear: boolean) => {
    if (!detail) return;
    setSimBusy(true);
    try {
      await api.simulateAnomaly({
        asset_key: detail.asset_key,
        metric_name: primarySimMetric.name,
        value: primarySimMetric.spike,
        duration_seconds: 180,
        clear,
      });
      await load();
      onMutated?.();
    } finally {
      setSimBusy(false);
    }
  };

  const handleDeleteAsset = async () => {
    if (!detail) return;
    setDeleting(true);
    try {
      await api.deleteAsset(detail.id);
      onClose();
      onMutated?.();
    } finally {
      setDeleting(false);
      setConfirmDelete(false);
    }
  };

  const diskPartitions = detail?.category === "infra" ? parseDiskPartitions(detail.metrics) : [];
  const watchedProcs = detail?.category === "infra" ? parseWatchedProcesses(detail.metrics) : [];
  const sslExpiryDays = detail?.metrics["http.ssl.expiry_days"]?.value;

  const seriesEntries = Object.entries(detail?.series || {}).filter(
    ([name]) =>
      !name.endsWith(".up") &&
      name !== "service.restarts.1h" &&
      !isPerMountDiskMetric(name) &&
      !isPerProcMetric(name) &&
      (!hasReplication ||
        (name !== "db.replication.io_running" && name !== "db.replication.sql_running"))
  );

  const heartbeat = detail
    ? formatRelativeHeartbeat(detail.last_seen_at, locale, detail.heartbeat_timeout_seconds)
    : null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#111111]/25 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        style={{ width: `min(100vw, ${effectiveWidth}px)` }}
        className={`relative flex h-full flex-col border-l border-[#dfdfdf] bg-white shadow-level-3 ${
          resizing ? "" : "transition-[width] duration-150"
        }`}
      >
        {/* 左侧可拖拽拉宽手柄 */}
        <div
          role="separator"
          aria-orientation="vertical"
          title={locale === "zh" ? "向左拖拽加宽抽屉" : "Drag left to widen drawer"}
          onMouseDown={startResize}
          className={`group absolute inset-y-0 -left-1.5 z-20 hidden w-3 cursor-col-resize items-center justify-center sm:flex ${
            resizing ? "bg-[#3ecf8e]/15" : ""
          }`}
        >
          <span
            className={`h-14 w-1 rounded-full transition-colors ${
              resizing
                ? "bg-[#3ecf8e]"
                : "bg-transparent group-hover:bg-[#3ecf8e]/80"
            }`}
          />
        </div>
        {/* 顶部标题栏 */}
        <div className="flex items-center justify-between border-b border-[#ededed] bg-white px-6 py-4">
          <div className="flex min-w-0 items-center gap-2.5">
            <h2 className="truncate text-[17px] font-semibold tracking-[-0.01em] text-[#111111]">
              {detail?.name ?? "..."}
            </h2>
            {detail && <StatusBadge status={detail.status} />}
            {detail && (
              <span className="rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-2 py-0.5 text-xs font-medium text-[#525252]">
                {detail.env}
              </span>
            )}
            {detail && detail.active_alerts > 0 && (
              <span className="rounded-full border border-[#fecaca] bg-[#fef2f2] px-2 py-0.5 text-xs font-medium tabular-nums text-[#b91c1c]">
                {detail.active_alerts} {t("assets.alertsBadge")}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            {detail && detail.collector_type !== "mock" && (
              confirmDelete ? (
                <div className="inline-flex items-center gap-1">
                  <button
                    type="button"
                    disabled={deleting}
                    onClick={handleDeleteAsset}
                    className="rounded-[6px] border border-[#fecaca] bg-[#fef2f2] px-2.5 py-1 text-xs font-medium text-[#b91c1c] hover:bg-[#fee2e2] disabled:opacity-50"
                  >
                    {t("drawer.confirmDeleteAsset")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(false)}
                    className="rounded-[6px] px-2 py-1 text-xs text-[#6b7280] hover:bg-[#fafafa]"
                  >
                    {t("rules.cancel")}
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => setConfirmDelete(true)}
                  title={t("drawer.deleteAsset")}
                  className="rounded-[6px] p-1.5 text-[#6b7280] transition-colors hover:bg-[#fef2f2] hover:text-[#b91c1c]"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              )
            )}
            <button
              type="button"
              onClick={onClose}
              className="rounded-[6px] p-1.5 text-[#525252] transition-colors hover:bg-[#fafafa] hover:text-[#111111]"
              aria-label={t("drawer.close")}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* 应用服务抽屉子视图切换：监控指标 / 服务日志 */}
        {detail?.category === "service" && (
          <div className="flex items-center gap-5 border-b border-[#ededed] bg-[#fafafa] px-6">
            {(["metrics", "logs"] as const).map((tab) => {
              const active = activeTab === tab;
              return (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setActiveTab(tab)}
                  className={`relative py-2.5 text-[13px] transition-colors ${
                    active
                      ? "font-semibold text-[#111111]"
                      : "text-[#525252] hover:text-[#111111]"
                  }`}
                >
                  {t(`drawer.tab.${tab}`)}
                  {active && (
                    <span className="absolute inset-x-0 bottom-0 h-[2px] rounded-full bg-[#111111]" />
                  )}
                </button>
              );
            })}
          </div>
        )}

        {/* 内容区 */}
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {loading && !detail ? (
            <div className="py-16 text-center text-sm text-[#525252]">{t("drawer.loading")}</div>
          ) : detail && detail.category === "service" && activeTab === "logs" ? (
            <ServiceLogsPanel assetId={detail.id} timeRange={timeRange} />
          ) : detail ? (
            <>
              {/* 元数据细线网格 */}
              <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
                <div className="grid grid-cols-3 divide-x divide-[#ededed] bg-[#fafafa]">
                  <div className="px-4 py-3">
                    <div className="text-xs text-[#6b7280]">{t("drawer.target")}</div>
                    <div className="mt-1 truncate text-[13px] tabular-nums text-[#111111]">
                      {detail.target || "—"}
                    </div>
                  </div>
                  <div className="px-4 py-3">
                    <div className="text-xs text-[#6b7280]">{t("drawer.collector")}</div>
                    <div className="mt-1 flex items-center gap-1.5 text-[13px] font-medium text-[#111111]">
                      <span>{detail.collector_type}</span>
                      {detail.agent_version && (
                        <span className="rounded-[4px] border border-[#e5e5e5] bg-white px-1.5 py-0.5 font-mono text-[11px] font-normal text-[#525252]">
                          v{detail.agent_version}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="px-4 py-3">
                    <div className="text-xs text-[#6b7280]">{t("drawer.lastSeen")}</div>
                    <div
                      className={`mt-1 text-[13px] font-medium tabular-nums ${
                        heartbeat?.stale ? "text-[#b91c1c]" : "text-[#111111]"
                      }`}
                      title={detail.last_seen_at ? new Date(detail.last_seen_at).toLocaleString() : ""}
                    >
                      {heartbeat ? heartbeat.text : "—"}
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 border-t border-[#ededed] px-4 py-3">
                  <span className="mr-1 text-xs font-medium text-[#6b7280]">
                    {t("drawer.labels")}
                  </span>
                  {Object.entries(detail.labels).map(([k, v]) => {
                    const kv = `${k}=${v}`;
                    const selected = activeLabel === kv;
                    return (
                      <button
                        key={k}
                        type="button"
                        onClick={() => onToggleLabel?.(kv)}
                        title={
                          selected ? t("assets.clearLabelFilter") : t("assets.filterByLabel")
                        }
                        className={`rounded-[4px] border px-2 py-0.5 text-xs transition-colors ${
                          selected
                            ? "border-[#3ecf8e] bg-[#f0fdf4] font-medium text-[#166534]"
                            : "border-[#e5e5e5] bg-[#fafafa] text-[#262626] hover:border-[#c7c7c7]"
                        }`}
                      >
                        {kv}
                      </button>
                    );
                  })}
                  {detail.diagnostics?.mysql_version && (
                    <span className="ml-auto rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-2 py-0.5 text-xs tabular-nums text-[#525252]">
                      MySQL {detail.diagnostics.mysql_version}
                    </span>
                  )}
                  {detail.diagnostics?.redis_version && (
                    <span className="ml-auto rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-2 py-0.5 text-xs tabular-nums text-[#525252]">
                      Redis {detail.diagnostics.redis_version}
                    </span>
                  )}
                  {detail.category === "service" &&
                    (detail.metrics["service.proc.mem_mb"] !== undefined ||
                      detail.metrics["service.proc.cpu_pct"] !== undefined) && (
                      <span className="ml-auto inline-flex items-center gap-2 rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-2 py-0.5 text-xs tabular-nums text-[#262626]">
                        {detail.metrics["service.proc.cpu_pct"] !== undefined && (
                          <span>CPU {detail.metrics["service.proc.cpu_pct"].value.toFixed(1)}%</span>
                        )}
                        {detail.metrics["service.proc.mem_mb"] !== undefined && (
                          <span>
                            MEM{" "}
                            {detail.metrics["service.proc.mem_mb"].value >= 1024
                              ? `${(detail.metrics["service.proc.mem_mb"].value / 1024).toFixed(2)} GB`
                              : `${detail.metrics["service.proc.mem_mb"].value.toFixed(0)} MB`}
                          </span>
                        )}
                      </span>
                    )}
                  {sslExpiryDays !== undefined && (
                    <span
                      title={detail.diagnostics?.ssl_expires_at || ""}
                      className={`ml-auto rounded-[4px] border px-2 py-0.5 text-xs font-medium tabular-nums ${
                        sslExpiryDays < 7
                          ? "border-[#fecaca] bg-[#fef2f2] text-[#b91c1c]"
                          : sslExpiryDays < 15
                          ? "border-[#fde68a] bg-[#fffbeb] text-[#b45309]"
                          : "border-[#bbf7d0] bg-[#f0fdf4] text-[#15803d]"
                      }`}
                    >
                      {t("ssl.expiry")} {sslExpiryDays.toFixed(0)} {t("ssl.days")}
                    </span>
                  )}
                </div>
              </div>

              {/* 关键进程存活状态（Go Agent 配置 --watch-procs 时展示） */}
              {watchedProcs.length > 0 && (
                <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
                  <div className="flex items-center justify-between border-b border-[#ededed] bg-[#fafafa] px-4 py-2.5">
                    <span className="text-[13px] font-semibold text-[#111111]">
                      {t("proc.title")}
                    </span>
                    <span className="text-xs tabular-nums text-[#6b7280]">
                      {watchedProcs.length}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-2 p-4">
                    {watchedProcs.map((proc) => (
                      <div
                        key={proc.name}
                        className={`inline-flex items-center gap-1.5 rounded-[6px] border px-2.5 py-1 text-xs font-medium ${
                          proc.up
                            ? "border-[#bbf7d0] bg-[#f0fdf4] text-[#15803d]"
                            : "border-[#fecaca] bg-[#fef2f2] text-[#b91c1c]"
                        }`}
                      >
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            proc.up ? "bg-[#22c55e]" : "bg-[#ef4444]"
                          }`}
                        />
                        <span className="font-mono">{proc.name}</span>
                        <span className="tabular-nums opacity-80">
                          {proc.up
                            ? `${t("proc.running")}${proc.count ? ` (${proc.count})` : ""}`
                            : t("proc.stopped")}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* 磁盘分区明细（区分系统盘与数据盘） */}
              {diskPartitions.length > 0 && (
                <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
                  <div className="flex items-center justify-between border-b border-[#ededed] bg-[#fafafa] px-4 py-2.5">
                    <span className="text-[13px] font-semibold text-[#111111]">
                      {t("disk.title")}
                    </span>
                    <span className="text-xs tabular-nums text-[#6b7280]">
                      {diskPartitions.length}
                    </span>
                  </div>
                  <div className="divide-y divide-[#ededed]">
                    {diskPartitions.map((part) => (
                      <div
                        key={part.mount}
                        className="flex items-center justify-between gap-4 px-4 py-2.5 text-[13px]"
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          <span className="rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-1.5 py-0.5 text-[11px] font-medium text-[#525252]">
                            {part.role === "system" ? t("disk.system") : t("disk.data")}
                          </span>
                          <span className="truncate font-mono text-[12px] font-medium text-[#111111]">
                            {part.mount}
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-4">
                          <span className="text-xs tabular-nums text-[#6b7280]">
                            {formatDiskCapacity(part.usedGb, part.totalGb)}
                          </span>
                          <MiniBar
                            value={part.usagePct}
                            warn={statusThresholds.infra_disk_warning}
                            crit={statusThresholds.infra_disk_critical}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* MySQL 主从复制状态面板（存在主从指标时展示） */}
              {hasReplication && (
                <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
                  <div className="flex items-center justify-between border-b border-[#ededed] bg-[#fafafa] px-4 py-2.5">
                    <span className="text-[13px] font-semibold text-[#111111]">
                      {t("db.rep.title")}
                    </span>
                    {detail.diagnostics?.source_host && (
                      <span className="text-xs tabular-nums text-[#525252]">
                        {t("db.rep.source")}: {detail.diagnostics.source_host}
                      </span>
                    )}
                  </div>
                  <div className="grid grid-cols-3 divide-x divide-[#ededed]">
                    <div className="px-4 py-3">
                      <div className="text-xs text-[#6b7280]">{t("db.rep.io")}</div>
                      <div className="mt-1">
                        <span
                          className={`inline-flex items-center rounded-[4px] border px-2 py-0.5 text-xs font-medium ${
                            ioRunning !== undefined && ioRunning >= 1
                              ? "border-[#bbf7d0] bg-[#f0fdf4] text-[#15803d]"
                              : "border-[#fecaca] bg-[#fef2f2] text-[#b91c1c]"
                          }`}
                        >
                          {ioRunning !== undefined && ioRunning >= 1
                            ? t("db.rep.running")
                            : t("db.rep.stopped")}
                        </span>
                      </div>
                    </div>
                    <div className="px-4 py-3">
                      <div className="text-xs text-[#6b7280]">{t("db.rep.sql")}</div>
                      <div className="mt-1">
                        <span
                          className={`inline-flex items-center rounded-[4px] border px-2 py-0.5 text-xs font-medium ${
                            sqlRunning !== undefined && sqlRunning >= 1
                              ? "border-[#bbf7d0] bg-[#f0fdf4] text-[#15803d]"
                              : "border-[#fecaca] bg-[#fef2f2] text-[#b91c1c]"
                          }`}
                        >
                          {sqlRunning !== undefined && sqlRunning >= 1
                            ? t("db.rep.running")
                            : t("db.rep.stopped")}
                        </span>
                      </div>
                    </div>
                    <div className="px-4 py-3">
                      <div className="text-xs text-[#6b7280]">{t("db.rep.lag")}</div>
                      <div className="mt-1 text-[14px] font-semibold tabular-nums text-[#111111]">
                        {formatMetricValue(repLag, "s")}
                      </div>
                    </div>
                  </div>
                  {detail.diagnostics?.replication_error && (
                    <div className="border-t border-[#fecaca] bg-[#fef2f2] px-4 py-2.5 text-xs text-[#b91c1c]">
                      {detail.diagnostics.replication_error}
                    </div>
                  )}
                </div>
              )}

              {/* 采集诊断错误提示（如连通失败或权限不足） */}
              {(detail.diagnostics?.last_error || detail.diagnostics?.replication_note) && (
                <div className="rounded-[8px] border border-[#fecaca] bg-[#fef2f2] px-4 py-2.5 text-xs text-[#b91c1c]">
                  {detail.diagnostics.last_error || detail.diagnostics.replication_note}
                </div>
              )}

              {/* 深色开发模式尖峰注入工具条 */}
              {(collectorMode === "mock" || collectorMode === "hybrid") &&
                detail.collector_type === "mock" && (
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-[8px] bg-[#1c1c1c] px-4 py-3 text-white">
                    <div className="flex items-center gap-2 font-mono text-xs text-[#e5e5e5]">
                      <Terminal className="h-3.5 w-3.5 text-[#3ecf8e]" />
                      <span>
                        {primarySimMetric.name}{" "}
                        <span className="text-[#3ecf8e]">→ {primarySimMetric.spike}</span>
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={simBusy}
                        onClick={() => handleSimulate(false)}
                        className="inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-[6px] bg-[#3ecf8e] px-3 text-xs font-medium text-[#111111] transition-colors hover:bg-[#24b47e] disabled:opacity-50"
                      >
                        <Zap className="h-3.5 w-3.5" />
                        {t("drawer.simulate")}
                      </button>
                      <button
                        type="button"
                        disabled={simBusy}
                        onClick={() => handleSimulate(true)}
                        className="inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-[6px] border border-[#3a3a3a] bg-[#262626] px-3 text-xs text-white transition-colors hover:border-[#737373] disabled:opacity-50"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        {t("drawer.restore")}
                      </button>
                    </div>
                  </div>
                )}

              {/* 指标趋势图（多图十字准线同步 + 可读名称/单位 + Avg/Max + 告警事件标注） */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-[14px] font-semibold text-[#111111]">
                    {t("drawer.metrics")}
                  </h3>
                  <span className="text-xs font-medium text-[#6b7280]">{detail.range}</span>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {seriesEntries.map(([metricName, pts], idx) => {
                    const color = CHART_COLORS[idx % CHART_COLORS.length];
                    const meta = getMetricMeta(metricName);
                    const latest = pts[pts.length - 1];
                    const unit = latest?.unit || meta?.unit || "";
                    const stats = computeStats(pts.map((p) => p.value));
                    const chartData = pts.map((p) => ({
                      tsMs: new Date(p.ts).getTime(),
                      time: formatShortTime(p.ts),
                      value: p.value,
                    }));

                    // 将同期关联告警事件映射到最接近的采样点用于垂直标注
                    const annotations: Array<{ time: string; type: string; key: number }> = [];
                    if (chartData.length > 0) {
                      const firstTs = chartData[0].tsMs;
                      const lastTs = chartData[chartData.length - 1].tsMs;
                      const matchedEvents = detail.events.filter(
                        (ev) =>
                          ev.metric_name === metricName &&
                          (ev.event_type === "firing" || ev.event_type === "resolved")
                      );
                      for (const ev of matchedEvents) {
                        const evMs = new Date(ev.created_at).getTime();
                        if (Number.isNaN(evMs) || evMs < firstTs || evMs > lastTs) continue;
                        let best = chartData[0];
                        let bestDiff = Math.abs(chartData[0].tsMs - evMs);
                        for (const pt of chartData) {
                          const d = Math.abs(pt.tsMs - evMs);
                          if (d < bestDiff) {
                            best = pt;
                            bestDiff = d;
                          }
                        }
                        annotations.push({ time: best.time, type: ev.event_type, key: ev.id });
                      }
                    }

                    return (
                      <div
                        key={metricName}
                        className="rounded-[12px] border border-[#dfdfdf] bg-white p-4"
                      >
                        <div className="mb-2 flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate text-[13px] font-medium text-[#111111]">
                              {getMetricLabel(metricName, locale)}
                            </div>
                            <div className="truncate font-mono text-[11px] text-[#6b7280]">
                              {metricName}
                            </div>
                          </div>
                          <span className="shrink-0 text-[15px] font-semibold tabular-nums text-[#111111]">
                            {formatMetricValue(stats.last, unit)}
                          </span>
                        </div>

                        <div
                          className="h-32 w-full"
                          onMouseEnter={() => setHoveredMetric(metricName)}
                          onMouseLeave={() =>
                            setHoveredMetric((prev) => (prev === metricName ? null : prev))
                          }
                        >
                          <ResponsiveContainer width="100%" height="100%">
                            <AreaChart
                              syncId="asset-drawer-series"
                              data={chartData}
                              margin={{ top: 4, right: 4, left: -16, bottom: 0 }}
                            >
                              <defs>
                                <linearGradient id={`drawer-grad-${idx}`} x1="0" y1="0" x2="0" y2="1">
                                  <stop offset="5%" stopColor={color} stopOpacity={0.14} />
                                  <stop offset="95%" stopColor={color} stopOpacity={0} />
                                </linearGradient>
                              </defs>
                              <CartesianGrid stroke="#efefef" strokeDasharray="2 2" vertical={false} />
                              <XAxis
                                dataKey="time"
                                tick={{ fill: "#525252", fontSize: 11 }}
                                tickLine={false}
                                axisLine={{ stroke: "#e5e5e5" }}
                                minTickGap={24}
                              />
                              <YAxis
                                tickFormatter={(v) => (unit === "%" ? `${v}%` : `${v}`)}
                                tick={{ fill: "#525252", fontSize: 11 }}
                                tickLine={false}
                                axisLine={false}
                              />
                              {meta?.threshold !== undefined && (
                                <ReferenceLine
                                  y={meta.threshold}
                                  stroke="#fca5a5"
                                  strokeDasharray="3 3"
                                />
                              )}
                              {annotations.map((ann) => (
                                <ReferenceLine
                                  key={ann.key}
                                  x={ann.time}
                                  stroke={ann.type === "firing" ? "#ef4444" : "#22c55e"}
                                  strokeDasharray="2 2"
                                  strokeWidth={1.25}
                                />
                              ))}
                              <Tooltip
                                isAnimationActive={false}
                                cursor={{ stroke: "#a3a3a3", strokeWidth: 1, strokeDasharray: "3 3" }}
                                wrapperStyle={
                                  hoveredMetric === metricName
                                    ? { zIndex: 20, pointerEvents: "none" }
                                    : { display: "none" }
                                }
                                formatter={(val: number) => [
                                  formatMetricValue(val, unit),
                                  getMetricLabel(metricName, locale),
                                ]}
                                contentStyle={TOOLTIP_STYLE}
                                itemStyle={{ color: "#ffffff", padding: 0 }}
                                labelStyle={{ color: "#a3a3a3", marginBottom: "2px" }}
                              />
                              <Area
                                type="monotone"
                                dataKey="value"
                                stroke={color}
                                strokeWidth={1.75}
                                fill={`url(#drawer-grad-${idx})`}
                                isAnimationActive={false}
                              />
                            </AreaChart>
                          </ResponsiveContainer>
                        </div>

                        {/* Grafana 风格紧凑统计条 */}
                        <div className="mt-2 flex items-center justify-between border-t border-[#ededed] pt-2 text-[11px] tabular-nums text-[#6b7280]">
                          <div className="flex items-center gap-3">
                            <span>
                              {t("chart.avg")}{" "}
                              <strong className="font-medium text-[#262626]">
                                {formatMetricValue(stats.avg, unit)}
                              </strong>
                            </span>
                            <span>
                              {t("chart.max")}{" "}
                              <strong className="font-medium text-[#262626]">
                                {formatMetricValue(stats.max, unit)}
                              </strong>
                            </span>
                          </div>
                          {annotations.length > 0 && (
                            <span className="inline-flex items-center gap-1 text-[#b91c1c]">
                              <span className="h-1.5 w-1.5 rounded-full bg-[#ef4444]" />
                              {annotations.length}
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* 近期关联告警 */}
              <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
                <div className="border-b border-[#ededed] bg-[#fafafa] px-4 py-3 text-[13px] font-semibold text-[#111111]">
                  {t("drawer.events")}
                </div>
                {detail.events.length === 0 ? (
                  <p className="px-4 py-6 text-center text-[13px] text-[#6b7280]">
                    {t("drawer.noEvents")}
                  </p>
                ) : (
                  <div className="divide-y divide-[#ededed]">
                    {detail.events.map((ev) => (
                      <div
                        key={ev.id}
                        className="flex items-center justify-between gap-3 px-4 py-3 text-[13px]"
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          <StatusBadge status={ev.event_type} />
                          <span className="truncate font-medium text-[#111111]">{ev.rule_name}</span>
                          <span className="truncate text-xs text-[#525252]">{ev.message}</span>
                        </div>
                        <span className="shrink-0 text-xs tabular-nums text-[#6b7280]">
                          {formatShortTime(ev.created_at)}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
};
