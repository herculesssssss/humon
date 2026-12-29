import React from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, Database, Globe, Server } from "lucide-react";
import { AssetItem, OverviewResponse } from "../api/client";
import { MiniBar, StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n/I18nContext";

interface OverviewPageProps {
  data: OverviewResponse | null;
  onSelectAsset: (assetId: number) => void;
  onNavigate: (tab: "overview" | "infra" | "db" | "service" | "alerts") => void;
}

function fmtTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  data,
  onSelectAsset,
  onNavigate,
}) => {
  const { t } = useI18n();

  if (!data) {
    return (
      <div className="rounded-lg border border-[#232C3D] bg-[#121721] p-10 text-center text-sm text-[#8B949E]">
        {t("overview.noData")}
      </div>
    );
  }

  const healthyCount = data.status_counts.healthy || 0;
  const infraTrend = data.trends.infra.map((p) => ({ ...p, time: fmtTime(p.ts) }));
  const serviceTrend = data.trends.service.map((p) => ({ ...p, time: fmtTime(p.ts) }));

  const categoryCards: Array<{
    key: "infra" | "db" | "service";
    label: string;
    icon: React.ReactNode;
  }> = [
    { key: "infra", label: t("nav.infra"), icon: <Server className="h-4 w-4 text-[#38BDF8]" /> },
    { key: "db", label: t("nav.db"), icon: <Database className="h-4 w-4 text-[#22C55E]" /> },
    { key: "service", label: t("nav.service"), icon: <Globe className="h-4 w-4 text-[#F59E0B]" /> },
  ];

  const renderPrimaryMetric = (asset: AssetItem) => {
    if (asset.category === "infra") {
      return <MiniBar value={asset.metrics["infra.cpu.usage_pct"]?.value} />;
    }
    if (asset.category === "db") {
      return <MiniBar value={asset.metrics["db.connections.usage_pct"]?.value} />;
    }
    const p95 = asset.metrics["http.latency.p95_ms"]?.value;
    return (
      <span className="font-mono text-xs tabular-nums text-[#E6EDF3]">
        {p95 !== undefined ? `${p95.toFixed(1)} ms` : "—"}
      </span>
    );
  };

  return (
    <div className="space-y-5">
      {/* 活跃告警横幅 */}
      {data.active_alerts > 0 && (
        <div className="flex items-center justify-between rounded-lg border border-[#EF4444]/40 bg-[#EF4444]/10 px-4 py-2.5 text-sm">
          <div className="flex items-center gap-2.5 text-[#EF4444]">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span className="font-medium tabular-nums">
              {t("overview.kpi.alerts")}: {data.active_alerts}
            </span>
          </div>
          <button
            onClick={() => onNavigate("alerts")}
            className="rounded border border-[#EF4444]/50 px-2.5 py-1 text-xs font-medium text-[#EF4444] hover:bg-[#EF4444]/15"
          >
            {t("overview.viewAlerts")}
          </button>
        </div>
      )}

      {/* 顶层 KPI 栏 */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        <KpiTile label={t("overview.kpi.assets")} value={String(data.total_assets)} />
        <KpiTile
          label={t("overview.kpi.healthy")}
          value={`${healthyCount}/${data.total_assets}`}
          accent={healthyCount === data.total_assets ? "text-[#22C55E]" : "text-[#F59E0B]"}
        />
        <KpiTile
          label={t("overview.kpi.alerts")}
          value={String(data.active_alerts)}
          accent={data.active_alerts > 0 ? "text-[#EF4444]" : "text-[#22C55E]"}
          onClick={() => onNavigate("alerts")}
        />
        <KpiTile
          label={t("overview.kpi.avgCpu")}
          value={`${data.avg_cpu_pct.toFixed(1)}%`}
          accent={data.avg_cpu_pct >= 80 ? "text-[#EF4444]" : undefined}
        />
        <KpiTile
          label={t("overview.kpi.avgMem")}
          value={`${data.avg_mem_pct.toFixed(1)}%`}
          accent={data.avg_mem_pct >= 85 ? "text-[#F59E0B]" : undefined}
        />
        <KpiTile
          label={t("overview.kpi.p95")}
          value={`${data.avg_p95_ms.toFixed(0)} ms`}
          accent={data.avg_p95_ms >= 250 ? "text-[#F59E0B]" : undefined}
        />
      </div>

      {/* 三大分类健康矩阵 */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {categoryCards.map(({ key, label, icon }) => {
          const stat = data.categories[key];
          return (
            <button
              key={key}
              type="button"
              onClick={() => onNavigate(key)}
              className="rounded-lg border border-[#232C3D] bg-[#121721] p-4 text-left transition-colors hover:border-[#38BDF8]/50 hover:bg-[#181F2C]"
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 text-sm font-medium text-[#E6EDF3]">
                  {icon}
                  <span>{label}</span>
                </div>
                <span className="font-mono text-lg font-semibold tabular-nums text-[#E6EDF3]">
                  {stat.total}
                </span>
              </div>
              <div className="mt-3 flex items-center gap-4 text-xs tabular-nums">
                <span className="text-[#22C55E]">
                  {t("status.healthy")} {stat.healthy}
                </span>
                <span className="text-[#F59E0B]">
                  {t("status.warning")} {stat.warning}
                </span>
                <span className="text-[#EF4444]">
                  {t("status.critical")}/{t("status.down")} {stat.critical + stat.down}
                </span>
              </div>
            </button>
          );
        })}
      </div>

      {/* 双 Recharts 趋势图 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-[#232C3D] bg-[#121721] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-medium text-[#E6EDF3]">{t("overview.trends.infra")}</h3>
            <span className="font-mono text-xs text-[#8B949E]">
              {data.trends.infra_asset || "—"}
            </span>
          </div>
          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={infraTrend} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
                <CartesianGrid stroke="#1E2636" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="time"
                  tick={{ fill: "#64748B", fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                  minTickGap={48}
                />
                <YAxis
                  domain={[0, 100]}
                  tick={{ fill: "#64748B", fontSize: 11 }}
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
                <Line
                  type="monotone"
                  dataKey="cpu"
                  name="CPU %"
                  stroke="#38BDF8"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="mem"
                  name="Memory %"
                  stroke="#22C55E"
                  strokeWidth={1.75}
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-[#232C3D] bg-[#121721] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-medium text-[#E6EDF3]">{t("overview.trends.service")}</h3>
            <span className="font-mono text-xs text-[#8B949E]">
              {data.trends.service_asset || "—"}
            </span>
          </div>
          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={serviceTrend} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
                <CartesianGrid stroke="#1E2636" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="time"
                  tick={{ fill: "#64748B", fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                  minTickGap={48}
                />
                <YAxis
                  tick={{ fill: "#64748B", fontSize: 11 }}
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
                <Line
                  type="monotone"
                  dataKey="p95_ms"
                  name="P95 (ms)"
                  stroke="#F59E0B"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="error_rate"
                  name="Error %"
                  stroke="#EF4444"
                  strokeWidth={1.75}
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* 重点关注资产表 */}
      <div className="overflow-hidden rounded-lg border border-[#232C3D] bg-[#121721]">
        <div className="border-b border-[#232C3D] px-4 py-3 text-sm font-medium text-[#E6EDF3]">
          {t("overview.priorityAssets")}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#181F2C] text-[#8B949E]">
              <tr className="whitespace-nowrap">
                <th className="px-3 py-2.5 font-medium">{t("assets.col.name")}</th>
                <th className="px-3 py-2.5 font-medium">{t("assets.col.env")}</th>
                <th className="px-3 py-2.5 font-medium">{t("assets.col.source")}</th>
                <th className="px-3 py-2.5 font-medium">{t("assets.col.status")}</th>
                <th className="px-3 py-2.5 font-medium">{t("assets.col.labels")}</th>
                <th className="px-3 py-2.5 font-medium">Signal</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#232C3D]">
              {data.assets.map((asset) => (
                <tr
                  key={asset.id}
                  onClick={() => onSelectAsset(asset.id)}
                  className="cursor-pointer hover:bg-[#181F2C]"
                >
                  <td className="px-4 py-2.5">
                    <div className="font-medium text-[#E6EDF3]">{asset.name}</div>
                    <div className="font-mono text-[11px] text-[#64748B]">{asset.target}</div>
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[#8B949E]">{asset.env}</td>
                  <td className="px-4 py-2.5 font-mono text-[#38BDF8]">{asset.collector_type}</td>
                  <td className="px-4 py-2.5">
                    <StatusBadge status={asset.status} />
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="flex flex-wrap gap-1">
                      {Object.entries(asset.labels)
                        .slice(0, 3)
                        .map(([k, v]) => (
                          <span
                            key={k}
                            className="rounded border border-[#232C3D] bg-[#0B0E14] px-1.5 py-0.5 font-mono text-[11px] text-[#8B949E]"
                          >
                            {k}={v}
                          </span>
                        ))}
                    </div>
                  </td>
                  <td className="px-4 py-2.5">{renderPrimaryMetric(asset)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

const KpiTile: React.FC<{
  label: string;
  value: string;
  accent?: string;
  onClick?: () => void;
}> = ({ label, value, accent, onClick }) => (
  <div
    onClick={onClick}
    className={`rounded-lg border border-[#232C3D] bg-[#121721] px-4 py-3 ${
      onClick ? "cursor-pointer hover:border-[#38BDF8]/50" : ""
    }`}
  >
    <div className="text-xs text-[#8B949E]">{label}</div>
    <div
      className={`mt-1.5 font-mono text-xl font-semibold tabular-nums ${accent ?? "text-[#E6EDF3]"}`}
    >
      {value}
    </div>
  </div>
);
