import React, { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, ArrowUpRight, ChevronRight, Database, Globe, Server } from "lucide-react";
import { api, AssetItem, OverviewResponse, StatusThresholds } from "../api/client";
import { Select } from "../components/Select";
import { MiniBar, StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n/I18nContext";
import {
  buildPercentAxis,
  computeStats,
  formatMetricValue,
  formatRelativeHeartbeat,
} from "../utils/metricsMeta";

interface OverviewPageProps {
  data: OverviewResponse | null;
  timeRange: string;
  statusThresholds: StatusThresholds;
  activeLabel: string;
  onToggleLabel: (label: string) => void;
  onSelectAsset: (assetId: number) => void;
  onNavigate: (tab: "overview" | "infra" | "db" | "service" | "alerts") => void;
}

interface InfraTrendPoint {
  time: string;
  cpu?: number;
  mem?: number;
}

interface ServiceTrendPoint {
  time: string;
  p95_ms?: number;
  error_rate?: number;
}

function fmtTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

const CHART_TOOLTIP_STYLE: React.CSSProperties = {
  backgroundColor: "#1c1c1c",
  border: "1px solid #2e2e2e",
  borderRadius: "6px",
  color: "#ffffff",
  fontSize: "13px",
  padding: "8px 12px",
  boxShadow: "0 8px 24px rgba(0,0,0,0.16)",
};

export const OverviewPage: React.FC<OverviewPageProps> = ({
  data,
  timeRange,
  statusThresholds,
  activeLabel,
  onToggleLabel,
  onSelectAsset,
  onNavigate,
}) => {
  const { locale, t } = useI18n();

  // 趋势图可选观测节点（默认跟随总览后端代表节点）
  const [selectedInfraId, setSelectedInfraId] = useState<string>("");
  const [selectedServiceId, setSelectedServiceId] = useState<string>("");
  const [customInfraTrend, setCustomInfraTrend] = useState<InfraTrendPoint[] | null>(null);
  const [customServiceTrend, setCustomServiceTrend] = useState<ServiceTrendPoint[] | null>(null);

  // 图例点击切换单条曲线显隐
  const [visibleSeries, setVisibleSeries] = useState({
    cpu: true,
    mem: true,
    p95: true,
    err: true,
  });
  const [hoveredTrend, setHoveredTrend] = useState<"infra" | "service" | null>(null);

  const infraAssets = useMemo(
    () => (data?.assets || []).filter((a) => a.category === "infra"),
    [data]
  );
  const serviceAssets = useMemo(
    () => (data?.assets || []).filter((a) => a.category === "service"),
    [data]
  );

  const defaultInfraAsset = useMemo(
    () =>
      infraAssets.find((a) => a.name === data?.trends.infra_asset) ?? infraAssets[0] ?? null,
    [infraAssets, data?.trends.infra_asset]
  );
  const defaultServiceAsset = useMemo(
    () =>
      serviceAssets.find((a) => a.name === data?.trends.service_asset) ?? serviceAssets[0] ?? null,
    [serviceAssets, data?.trends.service_asset]
  );

  // 若环境切换导致当前选择的节点不在列表中，重置回默认节点
  useEffect(() => {
    if (selectedInfraId && !infraAssets.some((a) => String(a.id) === selectedInfraId)) {
      setSelectedInfraId("");
      setCustomInfraTrend(null);
    }
  }, [infraAssets, selectedInfraId]);

  useEffect(() => {
    if (selectedServiceId && !serviceAssets.some((a) => String(a.id) === selectedServiceId)) {
      setSelectedServiceId("");
      setCustomServiceTrend(null);
    }
  }, [serviceAssets, selectedServiceId]);

  // 切换基础设施趋势节点时按需拉取真实时序
  useEffect(() => {
    if (!selectedInfraId || (defaultInfraAsset && selectedInfraId === String(defaultInfraAsset.id))) {
      setCustomInfraTrend(null);
      return;
    }
    let cancelled = false;
    api
      .assetDetail(Number(selectedInfraId), timeRange)
      .then((detail) => {
        if (cancelled) return;
        const cpuPts = detail.series["infra.cpu.usage_pct"] || [];
        const memMap = new Map(
          (detail.series["infra.mem.usage_pct"] || []).map((p) => [p.ts, p.value])
        );
        setCustomInfraTrend(
          cpuPts.map((p) => ({
            time: fmtTime(p.ts),
            cpu: p.value,
            mem: memMap.get(p.ts),
          }))
        );
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedInfraId, timeRange, defaultInfraAsset]);

  // 切换接口趋势节点时按需拉取真实时序
  useEffect(() => {
    if (
      !selectedServiceId ||
      (defaultServiceAsset && selectedServiceId === String(defaultServiceAsset.id))
    ) {
      setCustomServiceTrend(null);
      return;
    }
    let cancelled = false;
    api
      .assetDetail(Number(selectedServiceId), timeRange)
      .then((detail) => {
        if (cancelled) return;
        const p95Pts = detail.series["http.latency.p95_ms"] || [];
        const errMap = new Map(
          (detail.series["http.error.rate_pct"] || []).map((p) => [p.ts, p.value])
        );
        setCustomServiceTrend(
          p95Pts.map((p) => ({
            time: fmtTime(p.ts),
            p95_ms: p.value,
            error_rate: errMap.get(p.ts),
          }))
        );
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedServiceId, timeRange, defaultServiceAsset]);

  if (!data) {
    return (
      <div className="rounded-[12px] border border-[#dfdfdf] bg-[#fafafa] p-12 text-center text-sm text-[#525252]">
        {t("overview.noData")}
      </div>
    );
  }

  const healthyCount = data.status_counts.healthy || 0;
  const infraTrend: InfraTrendPoint[] =
    customInfraTrend ?? data.trends.infra.map((p) => ({ ...p, time: fmtTime(p.ts) }));
  const serviceTrend: ServiceTrendPoint[] =
    customServiceTrend ?? data.trends.service.map((p) => ({ ...p, time: fmtTime(p.ts) }));

  const activeInfraId = selectedInfraId || (defaultInfraAsset ? String(defaultInfraAsset.id) : "");
  const activeServiceId =
    selectedServiceId || (defaultServiceAsset ? String(defaultServiceAsset.id) : "");

  const cpuStats = computeStats(infraTrend.map((p) => p.cpu));
  const memStats = computeStats(infraTrend.map((p) => p.mem));
  const p95Stats = computeStats(serviceTrend.map((p) => p.p95_ms));
  const errStats = computeStats(serviceTrend.map((p) => p.error_rate));
  const errAxis = buildPercentAxis(serviceTrend.map((p) => p.error_rate));

  const toggleSeries = (key: keyof typeof visibleSeries) => {
    setVisibleSeries((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const categoryCards: Array<{
    key: "infra" | "db" | "service";
    label: string;
    icon: React.ReactNode;
  }> = [
    { key: "infra", label: t("nav.infra"), icon: <Server className="h-4 w-4 text-[#525252]" /> },
    { key: "db", label: t("nav.db"), icon: <Database className="h-4 w-4 text-[#525252]" /> },
    { key: "service", label: t("nav.service"), icon: <Globe className="h-4 w-4 text-[#525252]" /> },
  ];

  const renderPrimaryMetric = (asset: AssetItem) => {
    if (asset.category === "infra") {
      return (
        <MiniBar
          value={asset.metrics["infra.cpu.usage_pct"]?.value}
          warn={statusThresholds.infra_cpu_warning}
          crit={statusThresholds.infra_cpu_critical}
        />
      );
    }
    if (asset.category === "db") {
      return <MiniBar value={asset.metrics["db.connections.usage_pct"]?.value} />;
    }
    const p95 = asset.metrics["http.latency.p95_ms"]?.value;
    return (
      <span className="text-[13px] font-medium tabular-nums text-[#111111]">
        {p95 !== undefined ? `${p95.toFixed(1)} ms` : "—"}
      </span>
    );
  };

  return (
    <div className="space-y-6">
      {/* 页头 */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[24px] font-semibold leading-[1.25] tracking-[-0.02em] text-[#111111]">
            {t("overview.title")}
          </h1>
          <p className="mt-1 text-[14px] text-[#525252]">{t("overview.subtitle")}</p>
        </div>

        {data.active_alerts > 0 && (
          <button
            type="button"
            onClick={() => onNavigate("alerts")}
            className="inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-[6px] border border-[#fecaca] bg-[#fef2f2] px-3 py-1.5 text-[13px] font-medium text-[#b91c1c] transition-colors hover:bg-[#fee2e2]"
          >
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span className="tabular-nums">
              {t("overview.kpi.alerts")} · {data.active_alerts}
            </span>
            <ArrowUpRight className="h-4 w-4" />
          </button>
        )}
      </div>

      {/* 一体化 KPI 指标带 */}
      <section className="grid grid-cols-2 divide-x divide-y divide-[#ededed] overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white sm:grid-cols-3 lg:grid-cols-6 lg:divide-y-0">
        <MetricCell label={t("overview.kpi.assets")} value={String(data.total_assets)} />
        <MetricCell
          label={t("overview.kpi.healthy")}
          value={`${healthyCount}/${data.total_assets}`}
          dot={healthyCount === data.total_assets ? "bg-[#22c55e]" : "bg-[#f59e0b]"}
        />
        <MetricCell
          label={t("overview.kpi.alerts")}
          value={String(data.active_alerts)}
          tone={data.active_alerts > 0 ? "danger" : "ok"}
          onClick={() => onNavigate("alerts")}
        />
        <MetricCell
          label={t("overview.kpi.avgCpu")}
          value={`${data.avg_cpu_pct.toFixed(1)}%`}
          tone={
            data.avg_cpu_pct >= statusThresholds.infra_cpu_critical
              ? "danger"
              : data.avg_cpu_pct >= statusThresholds.infra_cpu_warning
                ? "warn"
                : undefined
          }
        />
        <MetricCell
          label={t("overview.kpi.avgMem")}
          value={`${data.avg_mem_pct.toFixed(1)}%`}
          tone={
            data.avg_mem_pct >= statusThresholds.infra_mem_critical
              ? "danger"
              : data.avg_mem_pct >= statusThresholds.infra_mem_warning
                ? "warn"
                : undefined
          }
        />
        <MetricCell
          label={t("overview.kpi.p95")}
          value={`${data.avg_p95_ms.toFixed(0)} ms`}
          tone={data.avg_p95_ms >= 250 ? "warn" : undefined}
        />
      </section>

      {/* 分类健康比例分布带 */}
      <section className="grid grid-cols-1 divide-y divide-[#ededed] overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-[#fafafa] md:grid-cols-3 md:divide-x md:divide-y-0">
        {categoryCards.map(({ key, label, icon }) => {
          const stat = data.categories[key];
          const total = Math.max(1, stat.total);
          const critTotal = stat.critical + stat.down;
          const healthyPct = (stat.healthy / total) * 100;
          const warnPct = (stat.warning / total) * 100;
          const critPct = (critTotal / total) * 100;

          return (
            <button
              key={key}
              type="button"
              onClick={() => onNavigate(key)}
              className="group flex flex-col justify-between p-4 text-left transition-colors hover:bg-white"
            >
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-[14px] font-medium text-[#111111]">
                  {icon}
                  {label}
                </span>
                <span className="flex items-center gap-1 text-[17px] font-semibold tabular-nums text-[#111111]">
                  {stat.total}
                  <ChevronRight className="h-4 w-4 text-[#8c8c8c] transition-transform group-hover:translate-x-0.5 group-hover:text-[#111111]" />
                </span>
              </div>

              <div className="mt-3 flex h-1.5 w-full overflow-hidden rounded-full bg-[#e5e5e5]">
                {stat.healthy > 0 && (
                  <div className="h-full bg-[#3ecf8e]" style={{ width: `${healthyPct}%` }} />
                )}
                {stat.warning > 0 && (
                  <div className="h-full bg-[#f59e0b]" style={{ width: `${warnPct}%` }} />
                )}
                {critTotal > 0 && (
                  <div className="h-full bg-[#ef4444]" style={{ width: `${critPct}%` }} />
                )}
              </div>

              <div className="mt-2.5 flex items-center gap-4 text-xs tabular-nums text-[#525252]">
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[#22c55e]" />
                  {t("status.healthy")}{" "}
                  <strong className="font-semibold text-[#111111]">{stat.healthy}</strong>
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[#f59e0b]" />
                  {t("status.warning")}{" "}
                  <strong className="font-semibold text-[#111111]">{stat.warning}</strong>
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[#ef4444]" />
                  {t("status.critical")}{" "}
                  <strong className="font-semibold text-[#111111]">{critTotal}</strong>
                </span>
              </div>
            </button>
          );
        })}
      </section>

      {/* 双趋势图表区（联动十字准线 + 节点切换 + 可交互图例与 Last/Avg/Max 统计表） */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* 基础设施趋势 */}
        <div className="rounded-[12px] border border-[#dfdfdf] bg-white p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-[15px] font-semibold text-[#111111]">
                {t("overview.trends.infra")}
              </h2>
              <div className="mt-1.5 flex items-center gap-3 text-xs">
                <LegendToggle
                  color="#111111"
                  label="CPU %"
                  active={visibleSeries.cpu}
                  onClick={() => toggleSeries("cpu")}
                />
                <LegendToggle
                  color="#16a34a"
                  label="Memory %"
                  active={visibleSeries.mem}
                  onClick={() => toggleSeries("mem")}
                />
                <span className="flex items-center gap-1.5 text-[#6b7280]">
                  <span className="h-px w-3 border-t border-dashed border-[#ef4444]" />{" "}
                  {statusThresholds.infra_cpu_critical}%
                </span>
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              {infraAssets.length > 0 && (
                <Select
                  ariaLabel="infra-trend-asset"
                  value={activeInfraId}
                  onChange={setSelectedInfraId}
                  align="right"
                  options={infraAssets.map((a) => ({
                    value: String(a.id),
                    label: a.name,
                    hint: a.env,
                  }))}
                  className="w-36"
                />
              )}
              {activeInfraId && (
                <button
                  type="button"
                  onClick={() => onSelectAsset(Number(activeInfraId))}
                  title={t("overview.inspectAsset")}
                  className="flex h-8 w-8 items-center justify-center rounded-[6px] border border-[#dfdfdf] bg-white text-[#525252] transition-colors hover:border-[#111111] hover:text-[#111111]"
                >
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          <div
            className="h-52 w-full"
            onMouseEnter={() => setHoveredTrend("infra")}
            onMouseLeave={() => setHoveredTrend((prev) => (prev === "infra" ? null : prev))}
          >
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                syncId="overview-trends"
                data={infraTrend}
                margin={{ top: 8, right: 8, left: -12, bottom: 0 }}
              >
                <CartesianGrid stroke="#efefef" strokeDasharray="2 2" vertical={false} />
                <XAxis
                  dataKey="time"
                  tick={{ fill: "#525252", fontSize: 12 }}
                  tickLine={false}
                  axisLine={{ stroke: "#e5e5e5" }}
                  minTickGap={48}
                />
                <YAxis
                  domain={[0, 100]}
                  ticks={[0, 25, 50, 75, 100]}
                  tickFormatter={(v) => `${v}%`}
                  tick={{ fill: "#525252", fontSize: 12 }}
                  tickLine={false}
                  axisLine={false}
                />
                <ReferenceLine
                  y={statusThresholds.infra_cpu_critical}
                  stroke="#fca5a5"
                  strokeDasharray="3 3"
                />
                <Tooltip
                  isAnimationActive={false}
                  cursor={{ stroke: "#a3a3a3", strokeWidth: 1, strokeDasharray: "3 3" }}
                  wrapperStyle={
                    hoveredTrend === "infra"
                      ? { zIndex: 20, pointerEvents: "none" }
                      : { display: "none" }
                  }
                  contentStyle={CHART_TOOLTIP_STYLE}
                  itemStyle={{ color: "#ffffff" }}
                  labelStyle={{ color: "#d4d4d4", marginBottom: "4px" }}
                />
                {visibleSeries.cpu && (
                  <Line
                    type="monotone"
                    dataKey="cpu"
                    name="CPU %"
                    stroke="#111111"
                    strokeWidth={2}
                    dot={false}
                    activeDot={{ r: 4, fill: "#111111", stroke: "#ffffff", strokeWidth: 1.5 }}
                    isAnimationActive={false}
                  />
                )}
                {visibleSeries.mem && (
                  <Line
                    type="monotone"
                    dataKey="mem"
                    name="Memory %"
                    stroke="#16a34a"
                    strokeWidth={2}
                    dot={false}
                    activeDot={{ r: 4, fill: "#16a34a", stroke: "#ffffff", strokeWidth: 1.5 }}
                    isAnimationActive={false}
                  />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>

          {/* Grafana 风格指标统计表 */}
          <div className="mt-3 divide-y divide-[#f2f2f2] border-t border-[#ededed] pt-2 text-xs tabular-nums">
            <LegendStatRow
              color="#111111"
              name="CPU"
              last={formatMetricValue(cpuStats.last, "%")}
              avg={formatMetricValue(cpuStats.avg, "%")}
              max={formatMetricValue(cpuStats.max, "%")}
              dimmed={!visibleSeries.cpu}
              t={t}
            />
            <LegendStatRow
              color="#16a34a"
              name="Memory"
              last={formatMetricValue(memStats.last, "%")}
              avg={formatMetricValue(memStats.avg, "%")}
              max={formatMetricValue(memStats.max, "%")}
              dimmed={!visibleSeries.mem}
              t={t}
            />
          </div>
        </div>

        {/* 核心接口延迟与错误率 */}
        <div className="rounded-[12px] border border-[#dfdfdf] bg-white p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-[15px] font-semibold text-[#111111]">
                {t("overview.trends.service")}
              </h2>
              <div className="mt-1.5 flex items-center gap-3 text-xs">
                <LegendToggle
                  color="#111111"
                  label="P95 (ms)"
                  active={visibleSeries.p95}
                  onClick={() => toggleSeries("p95")}
                />
                <LegendToggle
                  color="#dc2626"
                  label="Error %"
                  active={visibleSeries.err}
                  onClick={() => toggleSeries("err")}
                />
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              {serviceAssets.length > 0 && (
                <Select
                  ariaLabel="service-trend-asset"
                  value={activeServiceId}
                  onChange={setSelectedServiceId}
                  align="right"
                  options={serviceAssets.map((a) => ({
                    value: String(a.id),
                    label: a.name,
                    hint: a.env,
                  }))}
                  className="w-40"
                />
              )}
              {activeServiceId && (
                <button
                  type="button"
                  onClick={() => onSelectAsset(Number(activeServiceId))}
                  title={t("overview.inspectAsset")}
                  className="flex h-8 w-8 items-center justify-center rounded-[6px] border border-[#dfdfdf] bg-white text-[#525252] transition-colors hover:border-[#111111] hover:text-[#111111]"
                >
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          <div
            className="h-52 w-full"
            onMouseEnter={() => setHoveredTrend("service")}
            onMouseLeave={() => setHoveredTrend((prev) => (prev === "service" ? null : prev))}
          >
            <ResponsiveContainer width="100%" height="100%">
              <LineChart
                syncId="overview-trends"
                data={serviceTrend}
                margin={{ top: 8, right: 4, left: -8, bottom: 0 }}
              >
                <CartesianGrid stroke="#efefef" strokeDasharray="2 2" vertical={false} />
                <XAxis
                  dataKey="time"
                  tick={{ fill: "#525252", fontSize: 12 }}
                  tickLine={false}
                  axisLine={{ stroke: "#e5e5e5" }}
                  minTickGap={48}
                />
                <YAxis
                  yAxisId="left"
                  tickFormatter={(v) => `${v}ms`}
                  tick={{ fill: "#525252", fontSize: 12 }}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis
                  yAxisId="right"
                  orientation="right"
                  domain={errAxis.domain}
                  ticks={errAxis.ticks}
                  tickFormatter={(v) => `${v}%`}
                  tick={{ fill: "#525252", fontSize: 12 }}
                  tickLine={false}
                  axisLine={false}
                  width={38}
                />
                <Tooltip
                  isAnimationActive={false}
                  cursor={{ stroke: "#a3a3a3", strokeWidth: 1, strokeDasharray: "3 3" }}
                  wrapperStyle={
                    hoveredTrend === "service"
                      ? { zIndex: 20, pointerEvents: "none" }
                      : { display: "none" }
                  }
                  contentStyle={CHART_TOOLTIP_STYLE}
                  itemStyle={{ color: "#ffffff" }}
                  labelStyle={{ color: "#d4d4d4", marginBottom: "4px" }}
                />
                {visibleSeries.p95 && (
                  <Line
                    yAxisId="left"
                    type="monotone"
                    dataKey="p95_ms"
                    name="P95 (ms)"
                    stroke="#111111"
                    strokeWidth={2}
                    dot={false}
                    activeDot={{ r: 4, fill: "#111111", stroke: "#ffffff", strokeWidth: 1.5 }}
                    isAnimationActive={false}
                  />
                )}
                {visibleSeries.err && (
                  <Line
                    yAxisId="right"
                    type="monotone"
                    dataKey="error_rate"
                    name="Error %"
                    stroke="#dc2626"
                    strokeWidth={2}
                    dot={false}
                    activeDot={{ r: 4, fill: "#dc2626", stroke: "#ffffff", strokeWidth: 1.5 }}
                    isAnimationActive={false}
                  />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-3 divide-y divide-[#f2f2f2] border-t border-[#ededed] pt-2 text-xs tabular-nums">
            <LegendStatRow
              color="#111111"
              name="P95"
              last={formatMetricValue(p95Stats.last, "ms", 1)}
              avg={formatMetricValue(p95Stats.avg, "ms", 1)}
              max={formatMetricValue(p95Stats.max, "ms", 1)}
              dimmed={!visibleSeries.p95}
              t={t}
            />
            <LegendStatRow
              color="#dc2626"
              name="Error"
              last={formatMetricValue(errStats.last, "%", 2)}
              avg={formatMetricValue(errStats.avg, "%", 2)}
              max={formatMetricValue(errStats.max, "%", 2)}
              dimmed={!visibleSeries.err}
              t={t}
            />
          </div>
        </div>
      </section>

      {/* 重点关注资产表 */}
      <section className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
        <div className="flex items-center justify-between border-b border-[#ededed] px-5 py-3.5">
          <h2 className="text-[15px] font-semibold text-[#111111]">
            {t("overview.priorityAssets")}
          </h2>
          <span className="text-xs font-medium tabular-nums text-[#6b7280]">
            {data.assets.length}
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <thead className="border-b border-[#ededed] bg-[#fafafa] text-xs text-[#525252]">
              <tr className="whitespace-nowrap">
                <th className="px-5 py-2.5 font-medium">{t("assets.col.name")}</th>
                <th className="px-4 py-2.5 font-medium">{t("assets.col.env")}</th>
                <th className="px-4 py-2.5 font-medium">{t("assets.col.source")}</th>
                <th className="px-4 py-2.5 font-medium">{t("assets.col.status")}</th>
                <th className="px-4 py-2.5 font-medium">{t("assets.col.labels")}</th>
                <th className="px-5 py-2.5 font-medium">{t("overview.col.signal")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#ededed]">
              {data.assets.map((asset) => {
                const hb = formatRelativeHeartbeat(
                  asset.last_seen_at,
                  locale,
                  asset.heartbeat_timeout_seconds
                );
                return (
                  <tr
                    key={asset.id}
                    onClick={() => onSelectAsset(asset.id)}
                    className="group cursor-pointer transition-colors hover:bg-[#fafafa]"
                  >
                    <td className="px-5 py-3">
                      <div className="flex items-center gap-2">
                        <span className="text-[14px] font-medium text-[#111111]">{asset.name}</span>
                        {asset.active_alerts > 0 && (
                          <span className="rounded-full border border-[#fecaca] bg-[#fef2f2] px-1.5 py-0.5 text-[11px] font-medium tabular-nums text-[#b91c1c]">
                            {asset.active_alerts} {t("assets.alertsBadge")}
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 flex items-center gap-1.5 text-[12px] tabular-nums text-[#6b7280]">
                        <span>{asset.target}</span>
                        <span className="text-[#d4d4d4]">·</span>
                        <span className={hb.stale ? "font-medium text-[#b91c1c]" : ""}>
                          {hb.text}
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-[13px] font-medium text-[#525252]">
                      {asset.env}
                    </td>
                    <td className="px-4 py-3">
                      <span className="rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-2 py-0.5 text-xs font-medium text-[#262626]">
                        {asset.collector_type}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={asset.status} />
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1.5">
                        {Object.entries(asset.labels)
                          .slice(0, 3)
                          .map(([k, v]) => {
                            const kv = `${k}=${v}`;
                            const selected = activeLabel === kv;
                            return (
                              <button
                                key={k}
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onToggleLabel(kv);
                                }}
                                title={
                                  selected
                                    ? t("assets.clearLabelFilter")
                                    : t("assets.filterByLabel")
                                }
                                className={`rounded-[4px] border px-2 py-0.5 text-xs transition-colors ${
                                  selected
                                    ? "border-[#3ecf8e] bg-[#f0fdf4] font-medium text-[#166534]"
                                    : "border-[#e5e5e5] bg-[#fafafa] text-[#525252] hover:border-[#c7c7c7] hover:text-[#111111]"
                                }`}
                              >
                                {kv}
                              </button>
                            );
                          })}
                      </div>
                    </td>
                    <td className="px-5 py-3">
                      <div className="flex items-center justify-between gap-2">
                        {renderPrimaryMetric(asset)}
                        <ChevronRight className="h-4 w-4 text-[#a3a3a3] transition-transform group-hover:translate-x-0.5 group-hover:text-[#111111]" />
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};

const LegendToggle: React.FC<{
  color: string;
  label: string;
  active: boolean;
  onClick: () => void;
}> = ({ color, label, active, onClick }) => (
  <button
    type="button"
    onClick={onClick}
    className={`inline-flex items-center gap-1.5 rounded-[4px] px-1 py-0.5 transition-opacity hover:bg-[#fafafa] ${
      active ? "text-[#262626]" : "text-[#9a9a9a] line-through opacity-60"
    }`}
  >
    <span className="h-0.5 w-3" style={{ backgroundColor: color }} />
    <span>{label}</span>
  </button>
);

const LegendStatRow: React.FC<{
  color: string;
  name: string;
  last: string;
  avg: string;
  max: string;
  dimmed: boolean;
  t: (k: string) => string;
}> = ({ color, name, last, avg, max, dimmed, t }) => (
  <div
    className={`flex items-center justify-between py-1 ${dimmed ? "opacity-45" : ""}`}
  >
    <span className="flex items-center gap-2 font-medium text-[#262626]">
      <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
      {name}
    </span>
    <div className="flex items-center gap-4 text-[#6b7280]">
      <span>
        {t("chart.last")} <strong className="font-semibold text-[#111111]">{last}</strong>
      </span>
      <span>
        {t("chart.avg")} <strong className="font-medium text-[#262626]">{avg}</strong>
      </span>
      <span>
        {t("chart.max")} <strong className="font-medium text-[#262626]">{max}</strong>
      </span>
    </div>
  </div>
);

const MetricCell: React.FC<{
  label: string;
  value: string;
  dot?: string;
  tone?: "ok" | "warn" | "danger";
  onClick?: () => void;
}> = ({ label, value, dot, tone, onClick }) => {
  const valueColor =
    tone === "danger"
      ? "text-[#b91c1c]"
      : tone === "warn"
      ? "text-[#92400e]"
      : tone === "ok"
      ? "text-[#166534]"
      : "text-[#111111]";

  const content = (
    <>
      <div className="flex items-center gap-1.5 text-[13px] font-medium text-[#525252]">
        {dot && <span className={`h-2 w-2 rounded-full ${dot}`} />}
        <span className="truncate">{label}</span>
      </div>
      <div
        className={`mt-2 text-[26px] font-semibold leading-none tracking-[-0.025em] tabular-nums ${valueColor}`}
      >
        {value}
      </div>
    </>
  );

  if (onClick) {
    return (
      <button
        type="button"
        onClick={onClick}
        className="px-5 py-4 text-left transition-colors hover:bg-[#fafafa]"
      >
        {content}
      </button>
    );
  }

  return <div className="px-5 py-4">{content}</div>;
};
