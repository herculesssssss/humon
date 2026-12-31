import React, { useCallback, useEffect, useState } from "react";
import { Check, ChevronDown, ChevronRight, Copy, Radio, RefreshCw, Search } from "lucide-react";
import { api, AssetLogsResponse, LogEntryItem } from "../api/client";
import { useI18n } from "../i18n/I18nContext";

interface ServiceLogsPanelProps {
  assetId: number;
  timeRange: string;
}

type LevelFilter = "all" | "ERROR" | "WARN" | "INFO" | "DEBUG";

const LEVEL_STYLES: Record<LogEntryItem["level"], string> = {
  ERROR: "border-[#7f1d1d] bg-[#450a0a] text-[#fca5a5]",
  WARN: "border-[#78350f] bg-[#451a03] text-[#fcd34d]",
  INFO: "border-[#14532d] bg-[#052e16] text-[#6ee7b7]",
  DEBUG: "border-[#3f3f46] bg-[#27272a] text-[#a1a1aa]",
};

function formatLogTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  const ms = String(d.getMilliseconds()).padStart(3, "0");
  return `${hh}:${mm}:${ss}.${ms}`;
}

export const ServiceLogsPanel: React.FC<ServiceLogsPanelProps> = ({ assetId, timeRange }) => {
  const { t } = useI18n();
  const [level, setLevel] = useState<LevelFilter>("all");
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [liveTail, setLiveTail] = useState(false);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<AssetLogsResponse | null>(null);
  const [expandedIds, setExpandedIds] = useState<Record<number, boolean>>({});
  const [copiedId, setCopiedId] = useState<number | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(searchInput.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const loadLogs = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const res = await api.assetLogs(assetId, {
          level,
          q: debouncedQuery,
          range: timeRange,
          limit: 200,
        });
        setData(res);
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [assetId, level, debouncedQuery, timeRange]
  );

  useEffect(() => {
    loadLogs(false);
  }, [loadLogs]);

  useEffect(() => {
    if (!liveTail) return;
    const timer = window.setInterval(() => {
      loadLogs(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [liveTail, loadLogs]);

  const toggleExpand = (id: number) => {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const handleCopy = async (entry: LogEntryItem) => {
    const fullText = entry.stack_trace ? `${entry.message}\n${entry.stack_trace}` : entry.message;
    try {
      await navigator.clipboard.writeText(fullText);
      setCopiedId(entry.id);
      window.setTimeout(() => setCopiedId((curr) => (curr === entry.id ? null : curr)), 1500);
    } catch {
      // 忽略剪贴板权限受限
    }
  };

  const counts = data?.counts ?? { ERROR: 0, WARN: 0, INFO: 0, DEBUG: 0 };
  const allCount = counts.ERROR + counts.WARN + counts.INFO + counts.DEBUG;

  const levelTabs: Array<{ value: LevelFilter; label: string; count: number; tone?: string }> = [
    { value: "all", label: t("logs.level.all"), count: allCount },
    { value: "ERROR", label: "ERROR", count: counts.ERROR, tone: counts.ERROR > 0 ? "text-[#b91c1c]" : undefined },
    { value: "WARN", label: "WARN", count: counts.WARN, tone: counts.WARN > 0 ? "text-[#b45309]" : undefined },
    { value: "INFO", label: "INFO", count: counts.INFO },
    { value: "DEBUG", label: "DEBUG", count: counts.DEBUG },
  ];

  const primarySource = data?.entries[0]?.source || "app.log";

  return (
    <div className="space-y-3">
      {/* 筛选与实时跟踪工具条 */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center rounded-[6px] border border-[#e5e5e5] bg-[#fafafa] p-0.5">
          {levelTabs.map((item) => {
            const active = level === item.value;
            return (
              <button
                key={item.value}
                type="button"
                onClick={() => setLevel(item.value)}
                className={`inline-flex items-center gap-1.5 rounded-[4px] px-2.5 py-1 text-xs transition-colors ${
                  active
                    ? "bg-white font-medium text-[#111111] shadow-level-1 ring-1 ring-[#dfdfdf]"
                    : "text-[#525252] hover:text-[#111111]"
                }`}
              >
                <span className={item.tone ?? ""}>{item.label}</span>
                <span className="tabular-nums text-[#6b7280]">{item.count}</span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setLiveTail((v) => !v)}
            className={`inline-flex h-8 items-center gap-1.5 rounded-[6px] border px-2.5 text-xs font-medium transition-colors ${
              liveTail
                ? "border-[#3ecf8e] bg-[#f0fdf4] text-[#15803d]"
                : "border-[#dfdfdf] bg-white text-[#525252] hover:border-[#111111] hover:text-[#111111]"
            }`}
          >
            <Radio className={`h-3.5 w-3.5 ${liveTail ? "animate-pulse text-[#16a34a]" : ""}`} />
            <span>{t("logs.liveTail")}</span>
          </button>
          <button
            type="button"
            onClick={() => loadLogs(false)}
            title={t("logs.refresh")}
            className="flex h-8 w-8 items-center justify-center rounded-[6px] border border-[#dfdfdf] bg-white text-[#525252] transition-colors hover:border-[#111111] hover:text-[#111111]"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {/* 关键词搜索框 */}
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#6b7280]" />
        <input
          type="text"
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
          placeholder={t("logs.searchPlaceholder")}
          className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white pl-8 pr-3 text-[13px] text-[#111111] placeholder-[#8c8c8c] transition-colors focus:border-[#111111] focus:outline-none"
        />
      </div>

      {/* 深色终端日志画布 */}
      <div className="overflow-hidden rounded-[10px] border border-[#262626] bg-[#141414] text-[#e5e5e5]">
        <div className="flex items-center justify-between border-b border-[#262626] bg-[#1c1c1c] px-3.5 py-2 text-xs text-[#a3a3a3]">
          <div className="flex items-center gap-2 font-mono">
            <span
              className={`h-2 w-2 rounded-full ${liveTail ? "bg-[#3ecf8e]" : "bg-[#525252]"}`}
            />
            <span className="text-[#e5e5e5]">{primarySource}</span>
            <span className="text-[#525252]">·</span>
            <span>{timeRange}</span>
          </div>
          <span className="tabular-nums">
            {data?.total ?? 0} {t("logs.total")}
          </span>
        </div>

        {loading && !data ? (
          <div className="py-16 text-center text-xs text-[#8c8c8c]">{t("logs.loading")}</div>
        ) : !data || data.entries.length === 0 ? (
          <div className="py-16 text-center text-xs text-[#8c8c8c]">{t("logs.empty")}</div>
        ) : (
          <div className="max-h-[calc(100vh-250px)] divide-y divide-[#202020] overflow-x-hidden overflow-y-auto font-mono text-[12px] leading-[1.55]">
            {data.entries.map((entry) => {
              const hasStack = Boolean(entry.stack_trace);
              const isExpanded = Boolean(expandedIds[entry.id]);
              return (
                <div key={entry.id} className="px-3.5 py-2.5 transition-colors hover:bg-[#1a1a1a]">
                  <div className="flex min-w-0 items-start gap-2.5">
                    <span className="shrink-0 tabular-nums text-[#737373]">
                      {formatLogTime(entry.logged_at)}
                    </span>
                    <span
                      className={`shrink-0 rounded-[4px] border px-1.5 py-0 text-[10px] font-semibold leading-[18px] ${
                        LEVEL_STYLES[entry.level]
                      }`}
                    >
                      {entry.level}
                    </span>
                    <div className="min-w-0 flex-1 overflow-hidden">
                      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5">
                        {entry.logger && (
                          <span className="max-w-full truncate text-[#9ca3af]" title={entry.logger}>
                            {entry.logger}
                          </span>
                        )}
                        <span className="min-w-0 whitespace-pre-wrap break-words text-[#f5f5f5] [overflow-wrap:anywhere]">
                          {entry.message}
                        </span>
                      </div>

                      {hasStack && (
                        <div className="mt-1.5 flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => toggleExpand(entry.id)}
                            className="inline-flex items-center gap-1 rounded-[4px] border border-[#333333] bg-[#1f1f1f] px-2 py-0.5 text-[11px] text-[#d4d4d4] transition-colors hover:border-[#525252] hover:text-white"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-3 w-3" />
                            ) : (
                              <ChevronRight className="h-3 w-3" />
                            )}
                            <span>
                              {isExpanded ? t("logs.collapseStack") : t("logs.expandStack")} (
                              {entry.stack_lines} {t("logs.lines")})
                            </span>
                          </button>

                          <button
                            type="button"
                            onClick={() => handleCopy(entry)}
                            className="inline-flex items-center gap-1 rounded-[4px] border border-[#333333] bg-[#1f1f1f] px-2 py-0.5 text-[11px] text-[#a3a3a3] transition-colors hover:border-[#525252] hover:text-white"
                          >
                            {copiedId === entry.id ? (
                              <>
                                <Check className="h-3 w-3 text-[#3ecf8e]" />
                                <span className="text-[#3ecf8e]">{t("logs.copied")}</span>
                              </>
                            ) : (
                              <>
                                <Copy className="h-3 w-3" />
                                <span>{t("logs.copy")}</span>
                              </>
                            )}
                          </button>
                        </div>
                      )}

                      {hasStack && isExpanded && (
                        <pre className="mt-2 whitespace-pre-wrap break-words overflow-x-hidden rounded-[6px] border border-[#2a2a2a] border-l-2 border-l-[#ef4444] bg-[#0b0b0b] p-3 text-[11.5px] leading-[1.5] text-[#d4d4d4] [overflow-wrap:anywhere]">
                          {entry.stack_trace}
                        </pre>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
