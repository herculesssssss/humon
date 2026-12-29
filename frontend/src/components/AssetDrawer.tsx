import React, { useEffect, useState } from "react";
import { X, Zap, RotateCcw } from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, AssetDetail } from "../api/client";
import { useI18n } from "../i18n/I18nContext";
import { StatusBadge } from "./StatusBadge";

interface AssetDrawerProps {
  assetId: number | null;
  timeRange: string;
  collectorMode: string;
  onClose: () => void;
  onMutated?: () => void;
}

const CHART_COLORS = ["#38BDF8", "#22C55E", "#F59E0B", "#A78BFA"];

function formatShortTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const AssetDrawer: React.FC<AssetDrawerProps> = ({
  assetId,
  timeRange,
  collectorMode,
  onClose,
  onMutated,
}) => {
  const { t } = useI18n();
  const [detail, setDetail] = useState<AssetDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [simBusy, setSimBusy] = useState(false);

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
    if (assetId !== null) {
      load();
    } else {
      setDetail(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assetId, timeRange]);

  if (assetId === null) return null;

  const primarySimMetric =
    detail?.category === "infra"
      ? { name: "infra.cpu.usage_pct", spike: 95.5 }
      : detail?.category === "db"
      ? { name: "db.replication.lag_s", spike: 14.2 }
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

  const seriesEntries = Object.entries(detail?.series || {}).filter(
    ([name]) => !name.endsWith(".up") && name !== "service.restarts.1h"
  );

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-[1px]">
      <div className="flex h-full w-full max-w-2xl flex-col border-l border-[#232C3D] bg-[#0B0E14] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#232C3D] bg-[#121721] px-5 py-3.5">
          <div className="flex items-center gap-3 min-w-0">
            <h2 className="truncate text-base font-semibold text-[#E6EDF3]">
              {detail?.name ?? "..."}
            </h2>
            {detail && <StatusBadge status={detail.status} />}
            {detail && (
              <span className="rounded border border-[#232C3D] bg-[#181F2C] px-1.5 py-0.5 font-mono text-xs text-[#8B949E]">
                {detail.env}
              </span>
            )}
          </div>
          <button
            onClick={onClose}
            className="rounded p-1 text-[#8B949E] hover:bg-[#181F2C] hover:text-[#E6EDF3]"
            aria-label={t("drawer.close")}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {loading && !detail ? (
            <div className="py-12 text-center text-sm text-[#8B949E]">{t("drawer.loading")}</div>
          ) : detail ? (
            <>
              {/* 元数据卡片 */}
              <div className="rounded-lg border border-[#232C3D] bg-[#121721] p-4">
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-xs font-medium text-[#8B949E]">{t("drawer.meta")}</span>
                  {(collectorMode === "mock" || collectorMode === "hybrid") &&
                    detail.collector_type === "mock" && (
                      <div className="flex items-center gap-2">
                        <button
                          disabled={simBusy}
                          onClick={() => handleSimulate(false)}
                          className="inline-flex items-center gap-1 rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-2.5 py-1 text-xs font-medium text-[#EF4444] hover:bg-[#EF4444]/20 disabled:opacity-50"
                        >
                          <Zap className="h-3.5 w-3.5" />
                          {t("drawer.simulate")}
                        </button>
                        <button
                          disabled={simBusy}
                          onClick={() => handleSimulate(true)}
                          className="inline-flex items-center gap-1 rounded border border-[#232C3D] bg-[#181F2C] px-2.5 py-1 text-xs text-[#E6EDF3] hover:bg-[#232C3D] disabled:opacity-50"
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                          {t("drawer.restore")}
                        </button>
                      </div>
                    )}
                </div>
                <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3">
                  <div>
                    <div className="text-[#64748B]">{t("drawer.target")}</div>
                    <div className="mt-0.5 font-mono text-[#E6EDF3]">{detail.target || "—"}</div>
                  </div>
                  <div>
                    <div className="text-[#64748B]">{t("drawer.collector")}</div>
                    <div className="mt-0.5 font-mono text-[#38BDF8]">{detail.collector_type}</div>
                  </div>
                  <div>
                    <div className="text-[#64748B]">{t("drawer.lastSeen")}</div>
                    <div className="mt-0.5 font-mono tabular-nums text-[#E6EDF3]">
                      {detail.last_seen_at ? formatShortTime(detail.last_seen_at) : "—"}
                    </div>
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-[#232C3D] pt-3">
                  <span className="mr-1 text-xs text-[#64748B]">{t("drawer.labels")}:</span>
                  {Object.entries(detail.labels).map(([k, v]) => (
                    <span
                      key={k}
                      className="rounded border border-[#232C3D] bg-[#0B0E14] px-2 py-0.5 font-mono text-[11px] text-[#8B949E]"
                    >
                      {k}={v}
                    </span>
                  ))}
                </div>
              </div>

              {/* 指标趋势图（Recharts） */}
              <div className="space-y-3">
                <h3 className="text-xs font-medium text-[#8B949E]">
                  {t("drawer.metrics")} ({detail.range})
                </h3>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {seriesEntries.map(([metricName, pts], idx) => {
                    const color = CHART_COLORS[idx % CHART_COLORS.length];
                    const latest = pts[pts.length - 1];
                    const chartData = pts.map((p) => ({
                      time: formatShortTime(p.ts),
                      value: p.value,
                    }));
                    return (
                      <div
                        key={metricName}
                        className="rounded-lg border border-[#232C3D] bg-[#121721] p-3.5"
                      >
                        <div className="mb-2 flex items-baseline justify-between gap-2">
                          <span className="truncate font-mono text-xs text-[#8B949E]">
                            {metricName}
                          </span>
                          <span className="font-mono text-sm font-semibold tabular-nums text-[#E6EDF3]">
                            {latest ? `${latest.value}${latest.unit ? ` ${latest.unit}` : ""}` : "—"}
                          </span>
                        </div>
                        <div className="h-32 w-full">
                          <ResponsiveContainer width="100%" height="100%">
                            <AreaChart data={chartData} margin={{ top: 4, right: 4, left: -24, bottom: 0 }}>
                              <defs>
                                <linearGradient id={`grad-${idx}`} x1="0" y1="0" x2="0" y2="1">
                                  <stop offset="5%" stopColor={color} stopOpacity={0.28} />
                                  <stop offset="95%" stopColor={color} stopOpacity={0} />
                                </linearGradient>
                              </defs>
                              <CartesianGrid stroke="#1E2636" strokeDasharray="3 3" vertical={false} />
                              <XAxis
                                dataKey="time"
                                tick={{ fill: "#64748B", fontSize: 10 }}
                                tickLine={false}
                                axisLine={false}
                                minTickGap={24}
                              />
                              <YAxis
                                tick={{ fill: "#64748B", fontSize: 10 }}
                                tickLine={false}
                                axisLine={false}
                              />
                              <Tooltip
                                contentStyle={{
                                  backgroundColor: "#0B0E14",
                                  border: "1px solid #232C3D",
                                  borderRadius: "6px",
                                  fontSize: "12px",
                                }}
                              />
                              <Area
                                type="monotone"
                                dataKey="value"
                                stroke={color}
                                strokeWidth={1.75}
                                fill={`url(#grad-${idx})`}
                                isAnimationActive={false}
                              />
                            </AreaChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* 同期告警事件 */}
              <div className="rounded-lg border border-[#232C3D] bg-[#121721] p-4">
                <h3 className="mb-3 text-xs font-medium text-[#8B949E]">{t("drawer.events")}</h3>
                {detail.events.length === 0 ? (
                  <p className="text-xs text-[#64748B]">{t("drawer.noEvents")}</p>
                ) : (
                  <div className="divide-y divide-[#232C3D]">
                    {detail.events.map((ev) => (
                      <div key={ev.id} className="flex items-center justify-between gap-3 py-2 text-xs">
                        <div className="flex items-center gap-2 min-w-0">
                          <StatusBadge status={ev.event_type} />
                          <span className="truncate text-[#E6EDF3]">{ev.rule_name}</span>
                          <span className="truncate font-mono text-[#8B949E]">{ev.message}</span>
                        </div>
                        <span className="shrink-0 font-mono tabular-nums text-[#64748B]">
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
