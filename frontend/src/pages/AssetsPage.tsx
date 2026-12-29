import React, { useState } from "react";
import { Search } from "lucide-react";
import { AssetItem } from "../api/client";
import { MiniBar, StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n/I18nContext";

interface AssetsPageProps {
  category: "infra" | "db" | "service";
  assets: AssetItem[];
  onSelectAsset: (assetId: number) => void;
}

function fmtNum(val?: number, suffix = ""): string {
  if (val === undefined || Number.isNaN(val)) return "—";
  return `${val.toFixed(val >= 100 ? 0 : 1)}${suffix}`;
}

export const AssetsPage: React.FC<AssetsPageProps> = ({ category, assets, onSelectAsset }) => {
  const { t } = useI18n();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");

  const filtered = assets.filter((a) => {
    if (statusFilter !== "all" && a.status !== statusFilter) return false;
    if (search.trim()) {
      const q = search.trim().toLowerCase();
      const hay = `${a.name} ${a.asset_key} ${a.target} ${Object.entries(a.labels)
        .map(([k, v]) => `${k}=${v}`)
        .join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  return (
    <div className="space-y-4">
      {/* 筛选栏 */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[240px] flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#64748B]" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t("assets.searchPlaceholder")}
            className="w-full rounded border border-[#232C3D] bg-[#121721] py-2 pl-9 pr-3 text-xs text-[#E6EDF3] placeholder-[#64748B] outline-none focus:border-[#38BDF8]"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded border border-[#232C3D] bg-[#121721] px-3 py-2 text-xs text-[#E6EDF3] outline-none focus:border-[#38BDF8]"
        >
          <option value="all">{t("assets.filter.allStatus")}</option>
          <option value="healthy">{t("status.healthy")}</option>
          <option value="warning">{t("status.warning")}</option>
          <option value="critical">{t("status.critical")}</option>
          <option value="down">{t("status.down")}</option>
        </select>
      </div>

      {/* 资产紧凑表 */}
      <div className="overflow-hidden rounded-lg border border-[#232C3D] bg-[#121721]">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#181F2C] text-[#8B949E]">
              <tr className="whitespace-nowrap">
                <th className="px-3 py-2.5 font-medium">{t("assets.col.name")}</th>
                <th className="px-3 py-2.5 font-medium">{t("assets.col.env")}</th>
                <th className="px-3 py-2.5 font-medium">{t("assets.col.source")}</th>
                <th className="px-3 py-2.5 font-medium">{t("assets.col.status")}</th>
                {category === "infra" && (
                  <>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.cpu")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.mem")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.disk")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.load")}</th>
                  </>
                )}
                {category === "db" && (
                  <>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.conn")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.slow")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.lag")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.qps")}</th>
                  </>
                )}
                {category === "service" && (
                  <>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.reqRate")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.p95")}</th>
                    <th className="px-3 py-2.5 font-medium">{t("assets.col.errRate")}</th>
                  </>
                )}
                <th className="px-3 py-2.5 font-medium">{t("assets.col.labels")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#232C3D]">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={10} className="px-4 py-10 text-center text-[#64748B]">
                    {t("assets.empty")}
                  </td>
                </tr>
              ) : (
                filtered.map((a) => (
                  <tr
                    key={a.id}
                    onClick={() => onSelectAsset(a.id)}
                    className="cursor-pointer hover:bg-[#181F2C]"
                  >
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-[#E6EDF3]">{a.name}</div>
                      <div className="font-mono text-[11px] text-[#64748B]">{a.target}</div>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[#8B949E]">{a.env}</td>
                    <td className="px-4 py-2.5 font-mono text-[#38BDF8]">{a.collector_type}</td>
                    <td className="px-4 py-2.5">
                      <StatusBadge status={a.status} />
                    </td>
                    {category === "infra" && (
                      <>
                        <td className="px-4 py-2.5">
                          <MiniBar value={a.metrics["infra.cpu.usage_pct"]?.value} />
                        </td>
                        <td className="px-4 py-2.5">
                          <MiniBar value={a.metrics["infra.mem.usage_pct"]?.value} />
                        </td>
                        <td className="px-4 py-2.5">
                          <MiniBar value={a.metrics["infra.disk.usage_pct"]?.value} />
                        </td>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#E6EDF3]">
                          {fmtNum(a.metrics["infra.load.1m"]?.value)}
                        </td>
                      </>
                    )}
                    {category === "db" && (
                      <>
                        <td className="px-4 py-2.5">
                          <MiniBar value={a.metrics["db.connections.usage_pct"]?.value} />
                        </td>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#E6EDF3]">
                          {fmtNum(a.metrics["db.slow_queries.rate"]?.value)}
                        </td>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#E6EDF3]">
                          {fmtNum(a.metrics["db.replication.lag_s"]?.value, " s")}
                        </td>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#E6EDF3]">
                          {fmtNum(a.metrics["db.qps"]?.value)}
                        </td>
                      </>
                    )}
                    {category === "service" && (
                      <>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#E6EDF3]">
                          {fmtNum(a.metrics["http.req.rate"]?.value, " /s")}
                        </td>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#E6EDF3]">
                          {fmtNum(a.metrics["http.latency.p95_ms"]?.value, " ms")}
                        </td>
                        <td className="px-4 py-2.5 font-mono tabular-nums text-[#E6EDF3]">
                          {fmtNum(a.metrics["http.error.rate_pct"]?.value, "%")}
                        </td>
                      </>
                    )}
                    <td className="px-4 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {Object.entries(a.labels)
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
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
