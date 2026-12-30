import React, { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ChevronRight, Search } from "lucide-react";
import { AssetItem, StatusThresholds } from "../api/client";
import { MiniBar, StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n/I18nContext";
import { formatRelativeHeartbeat, parseDiskPartitions } from "../utils/metricsMeta";

interface AssetsPageProps {
  category: "infra" | "db" | "service";
  assets: AssetItem[];
  statusThresholds: StatusThresholds;
  activeLabel: string;
  onToggleLabel: (label: string) => void;
  onSelectAsset: (assetId: number) => void;
}

type SortKey =
  | "status"
  | "name"
  | "infra.cpu.usage_pct"
  | "infra.mem.usage_pct"
  | "infra.disk.usage_pct"
  | "infra.load.1m"
  | "db.connections.usage_pct"
  | "db.cache.hit_pct"
  | "db.slow_queries.rate"
  | "db.qps"
  | "http.req.rate"
  | "http.latency.p95_ms"
  | "http.error.rate_pct";

type SortDir = "asc" | "desc";

const STATUS_WEIGHT: Record<string, number> = {
  down: 0,
  critical: 1,
  warning: 2,
  healthy: 3,
};

function fmtNum(val?: number, suffix = ""): string {
  if (val === undefined || Number.isNaN(val)) return "—";
  return `${val.toFixed(val >= 100 ? 0 : 1)}${suffix}`;
}

export const AssetsPage: React.FC<AssetsPageProps> = ({
  category,
  assets,
  statusThresholds,
  activeLabel,
  onToggleLabel,
  onSelectAsset,
}) => {
  const { locale, t } = useI18n();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [sortKey, setSortKey] = useState<SortKey>("status");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  const statusCounts = useMemo(() => {
    const counts: Record<string, number> = {
      all: assets.length,
      healthy: 0,
      warning: 0,
      critical: 0,
      down: 0,
    };
    assets.forEach((a) => {
      counts[a.status] = (counts[a.status] || 0) + 1;
    });
    return counts;
  }, [assets]);

  const filtered = useMemo(() => {
    const list = assets.filter((a) => {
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

    return [...list].sort((a, b) => {
      const mul = sortDir === "asc" ? 1 : -1;
      if (sortKey === "name") return a.name.localeCompare(b.name) * mul;
      if (sortKey === "status") {
        const wa = STATUS_WEIGHT[a.status] ?? 9;
        const wb = STATUS_WEIGHT[b.status] ?? 9;
        if (wa !== wb) return (wa - wb) * mul;
        return a.name.localeCompare(b.name);
      }
      const va = a.metrics[sortKey]?.value ?? -Infinity;
      const vb = b.metrics[sortKey]?.value ?? -Infinity;
      if (va !== vb) return (va - vb) * mul;
      return a.name.localeCompare(b.name);
    });
  }, [assets, statusFilter, search, sortKey, sortDir]);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "name" || key === "status" ? "asc" : "desc");
    }
  };

  const renderSortButton = (key: SortKey, label: string) => (
    <button
      type="button"
      onClick={() => toggleSort(key)}
      className={`inline-flex items-center gap-1 transition-colors hover:text-[#111111] ${
        sortKey === key ? "font-semibold text-[#111111]" : ""
      }`}
    >
      <span>{label}</span>
      {sortKey === key &&
        (sortDir === "asc" ? (
          <ArrowUp className="h-3.5 w-3.5 text-[#111111]" />
        ) : (
          <ArrowDown className="h-3.5 w-3.5 text-[#111111]" />
        ))}
    </button>
  );

  const statusTabs: Array<{ value: string; label: string }> = [
    { value: "all", label: t("assets.filter.allStatus") },
    { value: "healthy", label: t("status.healthy") },
    { value: "warning", label: t("status.warning") },
    { value: "critical", label: t("status.critical") },
    { value: "down", label: t("status.down") },
  ];

  return (
    <div className="space-y-5">
      {/* 页头 */}
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex items-baseline gap-2.5">
          <h1 className="text-[24px] font-semibold leading-[1.25] tracking-[-0.02em] text-[#111111]">
            {t(`assets.title.${category}`)}
          </h1>
          <span className="text-[13px] font-medium tabular-nums text-[#6b7280]">
            {filtered.length} {t("assets.countSuffix")}
          </span>
        </div>
      </div>

      {/* 搜索与状态分段筛选 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative min-w-[240px] flex-1 max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#6b7280]" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t("assets.searchPlaceholder")}
            className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white pl-9 pr-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] transition-colors focus:border-[#111111] focus:outline-none"
          />
        </div>

        <div className="flex flex-wrap items-center rounded-[6px] border border-[#e5e5e5] bg-[#fafafa] p-0.5">
          {statusTabs.map((item) => {
            const active = statusFilter === item.value;
            const count = statusCounts[item.value] ?? 0;
            return (
              <button
                key={item.value}
                type="button"
                onClick={() => setStatusFilter(item.value)}
                className={`inline-flex items-center gap-1.5 rounded-[4px] px-2.5 py-1 text-[13px] transition-colors ${
                  active
                    ? "bg-white font-medium text-[#111111] shadow-level-1 ring-1 ring-[#dfdfdf]"
                    : "text-[#525252] hover:text-[#111111]"
                }`}
              >
                <span>{item.label}</span>
                <span className="text-xs font-medium tabular-nums text-[#6b7280]">{count}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* 统一资产表：数据库分类保持通用黄金信号列，主从细节在详情抽屉按能力展开 */}
      <div className="overflow-hidden rounded-[12px] border border-[#dfdfdf] bg-white">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <thead className="border-b border-[#ededed] bg-[#fafafa] text-xs text-[#525252]">
              <tr className="whitespace-nowrap">
                <th className="px-3.5 py-2.5 font-medium">
                  {renderSortButton("name", t("assets.col.name"))}
                </th>
                <th className="px-2.5 py-2.5 font-medium">{t("assets.col.env")}</th>
                <th className="px-2.5 py-2.5 font-medium">{t("assets.col.source")}</th>
                <th className="px-2.5 py-2.5 font-medium">
                  {renderSortButton("status", t("assets.col.status"))}
                </th>
                {category === "infra" && (
                  <>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("infra.cpu.usage_pct", t("assets.col.cpu"))}
                    </th>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("infra.mem.usage_pct", t("assets.col.mem"))}
                    </th>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("infra.disk.usage_pct", t("assets.col.disk"))}
                    </th>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("infra.load.1m", t("assets.col.load"))}
                    </th>
                  </>
                )}
                {category === "db" && (
                  <>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("db.connections.usage_pct", t("assets.col.conn"))}
                    </th>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("db.cache.hit_pct", t("assets.col.cacheHit"))}
                    </th>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("db.slow_queries.rate", t("assets.col.slow"))}
                    </th>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("db.qps", t("assets.col.qps"))}
                    </th>
                  </>
                )}
                {category === "service" && (
                  <>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("http.req.rate", t("assets.col.reqRate"))}
                    </th>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("http.latency.p95_ms", t("assets.col.p95"))}
                    </th>
                    <th className="px-2.5 py-2.5 font-medium">
                      {renderSortButton("http.error.rate_pct", t("assets.col.errRate"))}
                    </th>
                  </>
                )}
                <th className="px-3.5 py-2.5 font-medium">{t("assets.col.labels")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#ededed]">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={10} className="px-5 py-12 text-center text-[#6b7280]">
                    {t("assets.empty")}
                  </td>
                </tr>
              ) : (
                filtered.map((a) => {
                  const hb = formatRelativeHeartbeat(
                    a.last_seen_at,
                    locale,
                    a.heartbeat_timeout_seconds
                  );

                  return (
                    <tr
                      key={a.id}
                      onClick={() => onSelectAsset(a.id)}
                      className="group cursor-pointer transition-colors hover:bg-[#fafafa]"
                    >
                      <td className="whitespace-nowrap px-3.5 py-3">
                        <div className="flex items-center gap-2">
                          <span className="text-[14px] font-medium text-[#111111]">{a.name}</span>
                          {a.active_alerts > 0 && (
                            <span className="rounded-full border border-[#fecaca] bg-[#fef2f2] px-1.5 py-0.5 text-[11px] font-medium tabular-nums text-[#b91c1c]">
                              {a.active_alerts}
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 flex items-center gap-1.5 text-[12px] tabular-nums text-[#6b7280]">
                          <span>{a.target}</span>
                          <span className="text-[#d4d4d4]">·</span>
                          <span className={hb.stale ? "font-medium text-[#b91c1c]" : ""}>
                            {hb.text}
                          </span>
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-2.5 py-3 font-medium text-[#525252]">
                        {a.env}
                      </td>
                      <td className="whitespace-nowrap px-2.5 py-3">
                        <span className="inline-flex items-center gap-1 rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-2 py-0.5 text-xs font-medium text-[#262626]">
                          <span>{a.collector_type}</span>
                          {a.agent_version && (
                            <span className="font-mono text-[11px] font-normal text-[#6b7280]">
                              v{a.agent_version}
                            </span>
                          )}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-2.5 py-3">
                        <StatusBadge status={a.status} />
                      </td>
                      {category === "infra" && (() => {
                        const partitions = parseDiskPartitions(a.metrics);
                        const hottest =
                          partitions.length > 0
                            ? partitions.reduce((best, p) => (p.usagePct > best.usagePct ? p : best))
                            : null;
                        const diskTitle =
                          partitions.length > 0
                            ? partitions
                                .map(
                                  (p) =>
                                    `${p.role === "system" ? t("disk.system") : t("disk.data")} ${
                                      p.mount
                                    }: ${p.usagePct.toFixed(1)}%`
                                )
                                .join(" · ")
                            : undefined;
                        return (
                          <>
                            <td className="px-2.5 py-3">
                              <MiniBar
                                value={a.metrics["infra.cpu.usage_pct"]?.value}
                                warn={statusThresholds.infra_cpu_warning}
                                crit={statusThresholds.infra_cpu_critical}
                              />
                            </td>
                            <td className="px-2.5 py-3">
                              <MiniBar
                                value={a.metrics["infra.mem.usage_pct"]?.value}
                                warn={statusThresholds.infra_mem_warning}
                                crit={statusThresholds.infra_mem_critical}
                              />
                            </td>
                            <td className="px-2.5 py-3" title={diskTitle}>
                              <MiniBar
                                value={a.metrics["infra.disk.usage_pct"]?.value}
                                warn={statusThresholds.infra_disk_warning}
                                crit={statusThresholds.infra_disk_critical}
                              />
                              {partitions.length > 1 && hottest && (
                                <div className="mt-0.5 truncate text-[11px] text-[#6b7280]">
                                  {hottest.role === "system" ? t("disk.system") : t("disk.data")}{" "}
                                  {hottest.mount}
                                </div>
                              )}
                            </td>
                            <td className="whitespace-nowrap px-2.5 py-3 font-medium tabular-nums text-[#111111]">
                              {fmtNum(a.metrics["infra.load.1m"]?.value)}
                            </td>
                          </>
                        );
                      })()}
                      {category === "db" && (() => {
                        const hitVal = a.metrics["db.cache.hit_pct"]?.value;
                        const lowHit = hitVal !== undefined && hitVal < 90;
                        return (
                          <>
                            <td className="px-2.5 py-3">
                              <MiniBar value={a.metrics["db.connections.usage_pct"]?.value} />
                            </td>
                            <td
                              className={`whitespace-nowrap px-2.5 py-3 font-medium tabular-nums ${
                                lowHit ? "text-[#b45309]" : "text-[#111111]"
                              }`}
                            >
                              {fmtNum(hitVal, "%")}
                            </td>
                            <td className="whitespace-nowrap px-2.5 py-3 font-medium tabular-nums text-[#111111]">
                              {fmtNum(a.metrics["db.slow_queries.rate"]?.value)}
                            </td>
                            <td className="whitespace-nowrap px-2.5 py-3 font-medium tabular-nums text-[#111111]">
                              {fmtNum(a.metrics["db.qps"]?.value)}
                            </td>
                          </>
                        );
                      })()}
                      {category === "service" && (() => {
                        const reqRate = a.metrics["http.req.rate"]?.value;
                        const procMem = a.metrics["service.proc.mem_mb"]?.value;
                        const procCpu = a.metrics["service.proc.cpu_pct"]?.value;
                        const firstColTitle =
                          reqRate === undefined && (procMem !== undefined || procCpu !== undefined)
                            ? `CPU ${fmtNum(procCpu, "%")} · Mem ${fmtNum(procMem, " MB")}`
                            : undefined;
                        return (
                          <>
                            <td
                              className="whitespace-nowrap px-2.5 py-3 font-medium tabular-nums text-[#111111]"
                              title={firstColTitle}
                            >
                              {reqRate !== undefined
                                ? fmtNum(reqRate, " /s")
                                : procMem !== undefined
                                ? fmtNum(procMem, " MB")
                                : procCpu !== undefined
                                ? fmtNum(procCpu, "%")
                                : "—"}
                            </td>
                            <td className="whitespace-nowrap px-2.5 py-3 font-medium tabular-nums text-[#111111]">
                              {fmtNum(a.metrics["http.latency.p95_ms"]?.value, " ms")}
                            </td>
                            <td className="whitespace-nowrap px-2.5 py-3 font-medium tabular-nums text-[#111111]">
                              {fmtNum(a.metrics["http.error.rate_pct"]?.value, "%")}
                            </td>
                          </>
                        );
                      })()}
                      <td className="px-3.5 py-3">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1 whitespace-nowrap">
                            {Object.entries(a.labels)
                              .slice(0, category === "infra" ? 1 : 3)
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
                            {Object.keys(a.labels).length > (category === "infra" ? 1 : 3) && (
                              <span className="rounded-[4px] border border-[#e5e5e5] bg-[#fafafa] px-1.5 py-0.5 text-xs font-medium text-[#6b7280]">
                                +{Object.keys(a.labels).length - (category === "infra" ? 1 : 3)}
                              </span>
                            )}
                          </div>
                          <ChevronRight className="h-4 w-4 shrink-0 text-[#a3a3a3] transition-transform group-hover:translate-x-0.5 group-hover:text-[#111111]" />
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
