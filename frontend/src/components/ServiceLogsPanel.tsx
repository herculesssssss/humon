import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowDownWideNarrow,
  ArrowUpNarrowWide,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  FileSearch,
  Play,
  Radio,
  RefreshCw,
  Search,
  Square,
  Terminal,
  X,
} from "lucide-react";
import {
  api,
  AssetLogsResponse,
  FullLogSearchMatch,
  FullLogSearchResponse,
  LogEntryItem,
} from "../api/client";
import { useI18n } from "../i18n/I18nContext";
import { CompactSelect, CompactSelectOption } from "./CompactSelect";
import { DateTimeRangePicker } from "./DateTimeRangePicker";

interface ServiceLogsPanelProps {
  assetId: number;
  timeRange: string;
}

type LevelFilter = "all" | "ERROR" | "WARN" | "INFO" | "DEBUG";
type PanelMode = "recent" | "full_search";

const LEVEL_STYLES: Record<LogEntryItem["level"], string> = {
  ERROR: "border-[#7f1d1d] bg-[#450a0a] text-[#fca5a5]",
  WARN: "border-[#78350f] bg-[#451a03] text-[#fcd34d]",
  INFO: "border-[#14532d] bg-[#052e16] text-[#6ee7b7]",
  DEBUG: "border-[#3f3f46] bg-[#27272a] text-[#a1a1aa]",
};

function formatLogTime(iso: string, includeDate = false): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  const ms = String(d.getMilliseconds()).padStart(3, "0");
  if (!includeDate) {
    return `${hh}:${mm}:${ss}.${ms}`;
  }
  const mo = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${mo}-${day} ${hh}:${mm}:${ss}.${ms}`;
}

function localDateOffset(daysDelta: number): string {
  const d = new Date();
  d.setDate(d.getDate() + daysDelta);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val >= 100 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function highlightText(
  text: string,
  keyword: string,
  isRegex: boolean,
  caseSensitive: boolean
): React.ReactNode {
  const kw = keyword.trim();
  if (!kw || !text) return text;
  let re: RegExp;
  try {
    const pattern = isRegex ? kw : escapeRegExp(kw);
    re = new RegExp(`(${pattern})`, caseSensitive ? "g" : "gi");
  } catch {
    return text;
  }
  const parts = text.split(re);
  if (parts.length <= 1) return text;
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <mark
        key={idx}
        className="rounded-[2px] bg-[#3ecf8e]/30 px-0.5 text-[#ecfdf5] ring-1 ring-[#3ecf8e]/50"
      >
        {part}
      </mark>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    )
  );
}

export const ServiceLogsPanel: React.FC<ServiceLogsPanelProps> = ({ assetId, timeRange }) => {
  const { t } = useI18n();
  const [mode, setMode] = useState<PanelMode>("recent");

  // 实时日志流状态
  const [level, setLevel] = useState<LevelFilter>("all");
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [liveTail, setLiveTail] = useState(false);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<AssetLogsResponse | null>(null);
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // 全文检索状态（支持单日与跨天日期区间）
  const [fullStartDate, setFullStartDate] = useState<string>(() => localDateOffset(0));
  const [fullEndDate, setFullEndDate] = useState<string>(() => localDateOffset(0));
  const [startTime, setStartTime] = useState("00:00:00");
  const [endTime, setEndTime] = useState("23:59:59");
  const [fullLevel, setFullLevel] = useState<LevelFilter>("all");
  const [fullKeyword, setFullKeyword] = useState("");
  const [isRegex, setIsRegex] = useState(false);
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [contextLines, setContextLines] = useState(0);
  const [fullLimit, setFullLimit] = useState(200);
  const [fullOrder, setFullOrder] = useState<"desc" | "asc">("desc");
  const [fullLoading, setFullLoading] = useState(false);
  const [fullError, setFullError] = useState("");
  const [fullResult, setFullResult] = useState<FullLogSearchResponse | null>(null);
  const [scanChunksDone, setScanChunksDone] = useState(0);
  const [scanStoppedByUser, setScanStoppedByUser] = useState(false);
  const [scanHitBudget, setScanHitBudget] = useState(false);
  const [lastExecutedKeyword, setLastExecutedKeyword] = useState("");
  const [lastExecutedRegex, setLastExecutedRegex] = useState(false);
  const [lastExecutedCase, setLastExecutedCase] = useState(false);
  const [showCmd, setShowCmd] = useState(false);
  const [copiedCmd, setCopiedCmd] = useState(false);
  const abortCtrlRef = useRef<AbortController | null>(null);
  const stopRequestedRef = useRef(false);

  // 切换资产或卸载组件时中止进行中的分片检索，并重置结果避免误看上一个服务的数据
  useEffect(() => {
    stopRequestedRef.current = true;
    abortCtrlRef.current?.abort();
    abortCtrlRef.current = null;
    setFullLoading(false);
    setFullResult(null);
    setFullError("");
    setScanChunksDone(0);
    setScanStoppedByUser(false);
    setScanHitBudget(false);
    setExpandedIds({});
    return () => {
      stopRequestedRef.current = true;
      abortCtrlRef.current?.abort();
    };
  }, [assetId]);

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
    if (!liveTail || mode !== "recent") return;
    const timer = window.setInterval(() => {
      loadLogs(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [liveTail, mode, loadLogs]);

  const toggleExpand = (key: string) => {
    setExpandedIds((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleCopyText = async (key: string, fullText: string) => {
    try {
      await navigator.clipboard.writeText(fullText);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((curr) => (curr === key ? null : curr)), 1500);
    } catch {
      // 忽略剪贴板权限受限
    }
  };

  const handleCopyCommand = async () => {
    if (!fullResult?.command_preview) return;
    try {
      await navigator.clipboard.writeText(fullResult.command_preview);
      setCopiedCmd(true);
      window.setTimeout(() => setCopiedCmd(false), 1500);
    } catch {
      // 忽略剪贴板权限受限
    }
  };

  const handleStopSearch = () => {
    stopRequestedRef.current = true;
    abortCtrlRef.current?.abort();
    setScanStoppedByUser(true);
    setFullLoading(false);
  };

  const runChunkedFullSearch = async (
    resumeFromPrevious: boolean,
    orderOverride?: "desc" | "asc"
  ) => {
    setFullError("");
    setScanStoppedByUser(false);
    setScanHitBudget(false);

    const activeOrder = orderOverride ?? fullOrder;
    const trimmedKw = fullKeyword.trim();
    if (!trimmedKw && !fullStartDate && fullLevel === "all") {
      setFullError("请至少填写关键字、日期或日志级别中的一项检索条件");
      return;
    }

    abortCtrlRef.current?.abort();
    stopRequestedRef.current = false;
    setFullLoading(true);

    let accumulated: FullLogSearchResponse | null = resumeFromPrevious ? fullResult : null;
    let curStartOffset = resumeFromPrevious && fullResult ? fullResult.next_offset : 0;
    let fixedScanStart = resumeFromPrevious && fullResult ? fullResult.scan_start_offset : 0;
    let fixedScanEnd = resumeFromPrevious && fullResult ? fullResult.scan_end_offset : 0;
    let chunks = resumeFromPrevious ? scanChunksDone : 0;

    if (!resumeFromPrevious) {
      setFullResult(null);
      setScanChunksDone(0);
      setExpandedIds({});
    }
    setLastExecutedKeyword(trimmedKw);
    setLastExecutedRegex(isRegex);
    setLastExecutedCase(caseSensitive);

    const MAX_CONTINUOUS_MS = 180_000;
    const loopStartAt = Date.now();

    try {
      while (!stopRequestedRef.current) {
        const existingCount = accumulated?.entries.length ?? 0;
        const remainingLimit = Math.max(1, fullLimit - existingCount);

        const controller = new AbortController();
        abortCtrlRef.current = controller;

        const chunk = await api.searchAssetFullLogs(
          assetId,
          {
            date: fullStartDate,
            end_date: fullEndDate || fullStartDate,
            start_time: fullStartDate ? startTime : "",
            end_time: fullStartDate ? endTime : "",
            level: fullLevel,
            keyword: trimmedKw,
            is_regex: isRegex,
            case_sensitive: caseSensitive,
            context_lines: contextLines,
            limit: remainingLimit,
            max_seconds: 15,
            order: activeOrder,
            start_offset: curStartOffset,
            scan_start_offset: fixedScanStart,
            scan_end_offset: fixedScanEnd,
          },
          controller.signal
        );

        chunks += 1;
        setScanChunksDone(chunks);

        if (!accumulated) {
          fixedScanStart = chunk.scan_start_offset ?? 0;
          fixedScanEnd = chunk.scan_end_offset ?? chunk.file_size_bytes;
          accumulated = {
            ...chunk,
            scan_start_offset: fixedScanStart,
            scan_end_offset: fixedScanEnd,
            entries: [...chunk.entries],
            total_matched: chunk.entries.length,
          };
        } else {
          const mergedEntries = [...accumulated.entries, ...chunk.entries];
          accumulated = {
            ...accumulated,
            file_size_bytes: chunk.file_size_bytes || accumulated.file_size_bytes,
            scan_start_offset: fixedScanStart,
            scan_end_offset: fixedScanEnd || chunk.scan_end_offset,
            next_offset: chunk.next_offset,
            completed: chunk.completed,
            scanned_bytes: accumulated.scanned_bytes + chunk.scanned_bytes,
            duration_ms: accumulated.duration_ms + chunk.duration_ms,
            truncated: chunk.truncated,
            truncated_reason: chunk.truncated_reason,
            entries: mergedEntries,
            total_matched: mergedEntries.length,
          };
        }

        setFullResult(accumulated);

        const hitLimit =
          accumulated.entries.length >= fullLimit || chunk.truncated_reason === "limit_reached";
        const hitSize = chunk.truncated_reason === "size_limit";
        const offsetProgressed =
          activeOrder === "desc"
            ? curStartOffset === 0
              ? chunk.next_offset > fixedScanStart && chunk.next_offset < fixedScanEnd
              : chunk.next_offset < curStartOffset && chunk.next_offset > fixedScanStart
            : chunk.next_offset > curStartOffset;
        const canResumeMore =
          !chunk.completed &&
          chunk.truncated_reason === "timeout" &&
          offsetProgressed &&
          !hitLimit &&
          !hitSize;

        if (!canResumeMore) {
          break;
        }
        if (Date.now() - loopStartAt >= MAX_CONTINUOUS_MS) {
          setScanHitBudget(true);
          break;
        }
        curStartOffset = chunk.next_offset;
      }
    } catch (err) {
      if (stopRequestedRef.current || (err instanceof Error && err.name === "AbortError")) {
        setScanStoppedByUser(true);
      } else {
        setFullError(err instanceof Error ? err.message : "日志检索失败");
      }
    } finally {
      abortCtrlRef.current = null;
      setFullLoading(false);
    }
  };

  const handleFullSearch = async (e?: React.FormEvent) => {
    e?.preventDefault();
    await runChunkedFullSearch(false);
  };

  const handleOrderSwitch = (nextOrder: "desc" | "asc") => {
    if (nextOrder === fullOrder) return;
    setFullOrder(nextOrder);
    // 已有检索结果时自动按新排序重查，交互更丝滑
    if (fullResult) {
      void runChunkedFullSearch(false, nextOrder);
    }
  };

  const handleExportTxt = () => {
    if (!fullResult || fullResult.entries.length === 0) return;
    const lines: string[] = [];
    for (const entry of fullResult.entries) {
      if (entry.context_before?.length) {
        lines.push(...entry.context_before);
      }
      const prefix = `${formatLogTime(entry.logged_at, true)} [${entry.level}]${entry.logger ? " " + entry.logger : ""}`;
      lines.push(`${prefix} - ${entry.message}`);
      if (entry.stack_trace) {
        lines.push(entry.stack_trace);
      }
      if (entry.context_after?.length) {
        lines.push(...entry.context_after);
      }
      lines.push("");
    }
    const blob = new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const safeDate = !fullStartDate
      ? "all"
      : fullEndDate && fullEndDate !== fullStartDate
        ? `${fullStartDate}_${fullEndDate}`
        : fullStartDate;
    a.href = url;
    a.download = `${fullResult.source_file || "logs"}-${safeDate}.txt`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const counts = data?.counts ?? { ERROR: 0, WARN: 0, INFO: 0, DEBUG: 0 };
  const allCount = counts.ERROR + counts.WARN + counts.INFO + counts.DEBUG;

  const levelTabs: Array<{ value: LevelFilter; label: string; count: number; tone?: string }> = [
    { value: "all", label: t("logs.level.all"), count: allCount },
    {
      value: "ERROR",
      label: "ERROR",
      count: counts.ERROR,
      tone: counts.ERROR > 0 ? "text-[#b91c1c]" : undefined,
    },
    {
      value: "WARN",
      label: "WARN",
      count: counts.WARN,
      tone: counts.WARN > 0 ? "text-[#b45309]" : undefined,
    },
    { value: "INFO", label: "INFO", count: counts.INFO },
    { value: "DEBUG", label: "DEBUG", count: counts.DEBUG },
  ];

  const levelSelectOptions: Array<CompactSelectOption<LevelFilter>> = [
    { value: "all", label: t("logs.level.all") },
    { value: "ERROR", label: "ERROR", dotColor: "#ef4444" },
    { value: "WARN", label: "WARN", dotColor: "#f59e0b" },
    { value: "INFO", label: "INFO", dotColor: "#3ecf8e" },
    { value: "DEBUG", label: "DEBUG", dotColor: "#a1a1aa" },
  ];

  const contextSelectOptions: Array<CompactSelectOption<number>> = [
    { value: 0, label: `0 ${t("logs.lines")}` },
    { value: 3, label: `±3 ${t("logs.lines")}` },
    { value: 5, label: `±5 ${t("logs.lines")}` },
    { value: 10, label: `±10 ${t("logs.lines")}` },
  ];

  const limitSelectOptions: Array<CompactSelectOption<number>> = [
    { value: 100, label: "100 条" },
    { value: 200, label: "200 条" },
    { value: 500, label: "500 条" },
  ];

  const primarySource = data?.entries[0]?.source || "app.log";

  const truncatedText = (reason: string) => {
    if (reason === "timeout") return t("logs.full.truncated.timeout");
    if (reason === "size_limit") return t("logs.full.truncated.size");
    return t("logs.full.truncated.limit");
  };

  return (
    <div className="space-y-3">
      {/* 顶部模式切换栏 + 右侧情境操作 */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex items-center rounded-[7px] border border-[#e5e5e5] bg-[#fafafa] p-0.5">
          <button
            type="button"
            onClick={() => setMode("recent")}
            className={`inline-flex h-7 items-center gap-1.5 rounded-[5px] px-2.5 text-xs transition-colors ${
              mode === "recent"
                ? "bg-white font-medium text-[#111111] shadow-level-1 ring-1 ring-[#dfdfdf]"
                : "text-[#525252] hover:text-[#111111]"
            }`}
          >
            <Radio className="h-3.5 w-3.5" />
            <span>{t("logs.mode.recent")}</span>
          </button>
          <button
            type="button"
            onClick={() => setMode("full_search")}
            className={`inline-flex h-7 items-center gap-1.5 rounded-[5px] px-2.5 text-xs transition-colors ${
              mode === "full_search"
                ? "bg-white font-medium text-[#111111] shadow-level-1 ring-1 ring-[#dfdfdf]"
                : "text-[#525252] hover:text-[#111111]"
            }`}
          >
            <FileSearch className="h-3.5 w-3.5" />
            <span>{t("logs.mode.fullSearch")}</span>
          </button>
        </div>

        {mode === "recent" ? (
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
        ) : (
          data?.remote_search_ready && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#bbf7d0] bg-[#f0fdf4] px-2.5 py-1 text-[11px] font-medium leading-none text-[#15803d]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#16a34a]" />
              {t("logs.full.agentReady")}
            </span>
          )
        )}
      </div>

      {mode === "recent" ? (
        <>
          {/* 实时日志筛选行：级别分段 + 关键词搜索并排 */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex flex-wrap items-center rounded-[6px] border border-[#e5e5e5] bg-[#fafafa] p-0.5">
              {levelTabs.map((item) => {
                const active = level === item.value;
                return (
                  <button
                    key={item.value}
                    type="button"
                    onClick={() => setLevel(item.value)}
                    className={`inline-flex h-7 items-center gap-1.5 rounded-[4px] px-2.5 text-xs transition-colors ${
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

            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#8c8c8c]" />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder={t("logs.searchPlaceholder")}
                className="h-8 w-full rounded-[6px] border border-[#dfdfdf] bg-white pl-8 pr-7 text-xs text-[#111111] placeholder-[#8c8c8c] transition-colors focus:border-[#111111] focus:outline-none"
              />
              {searchInput && (
                <button
                  type="button"
                  onClick={() => setSearchInput("")}
                  aria-label="清空搜索"
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-[#a3a3a3] hover:bg-[#f4f4f5] hover:text-[#111111]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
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
                  const rowKey = `recent-${entry.id}`;
                  const hasStack = Boolean(entry.stack_trace);
                  const isExpanded = Boolean(expandedIds[rowKey]);
                  const fullCopyText = entry.stack_trace
                    ? `${entry.message}\n${entry.stack_trace}`
                    : entry.message;
                  return (
                    <div
                      key={entry.id}
                      className="group relative px-3.5 py-2.5 transition-colors hover:bg-[#1a1a1a]"
                    >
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
                        <div className="min-w-0 flex-1 overflow-hidden pr-6">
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
                                onClick={() => toggleExpand(rowKey)}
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
                            </div>
                          )}

                          {hasStack && isExpanded && (
                            <pre className="mt-2 whitespace-pre-wrap break-words overflow-x-hidden rounded-[6px] border border-[#2a2a2a] border-l-2 border-l-[#ef4444] bg-[#0b0b0b] p-3 text-[11.5px] leading-[1.5] text-[#d4d4d4] [overflow-wrap:anywhere]">
                              {entry.stack_trace}
                            </pre>
                          )}
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={() => handleCopyText(rowKey, fullCopyText)}
                        title={t("logs.copy")}
                        className={`absolute right-2.5 top-2 flex h-6 w-6 items-center justify-center rounded-[4px] border border-[#333333] bg-[#1f1f1f] text-[#a3a3a3] transition-opacity hover:border-[#525252] hover:text-white ${
                          copiedKey === rowKey ? "opacity-100" : "opacity-0 group-hover:opacity-100"
                        }`}
                      >
                        {copiedKey === rowKey ? (
                          <Check className="h-3 w-3 text-[#3ecf8e]" />
                        ) : (
                          <Copy className="h-3 w-3" />
                        )}
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      ) : (
        /* 全文检索面板：全自定义精致控件（零浏览器原生丑弹窗） */
        <div className="space-y-3">
          <form
            onSubmit={handleFullSearch}
            className="space-y-2.5 rounded-[10px] border border-[#e5e5e5] bg-[#fafafa] p-3"
          >
            {/* 第一行：主关键字输入（内嵌 Aa / .* 开关）+ 开始/停止按钮 */}
            <div className="flex items-center gap-2">
              <div className="relative flex flex-1 items-center">
                <Search className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-[#8c8c8c]" />
                <input
                  type="text"
                  value={fullKeyword}
                  onChange={(e) => setFullKeyword(e.target.value)}
                  placeholder={t("logs.full.keywordPlaceholder")}
                  className="h-9 w-full rounded-[6px] border border-[#dfdfdf] bg-white pl-8 pr-[92px] text-[13px] text-[#111111] placeholder-[#8c8c8c] transition-colors focus:border-[#111111] focus:outline-none"
                />
                <div className="absolute right-1.5 flex items-center gap-1">
                  {fullKeyword && (
                    <button
                      type="button"
                      onClick={() => setFullKeyword("")}
                      title="清空关键字"
                      className="flex h-6 w-6 items-center justify-center rounded-[4px] text-[#a3a3a3] transition-colors hover:bg-[#f4f4f5] hover:text-[#111111]"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setCaseSensitive((v) => !v)}
                    title={t("logs.full.caseSensitive")}
                    className={`flex h-6 items-center justify-center rounded-[4px] px-1.5 font-mono text-[11px] font-semibold transition-colors ${
                      caseSensitive
                        ? "bg-[#111111] text-white"
                        : "text-[#737373] hover:bg-[#f4f4f5] hover:text-[#111111]"
                    }`}
                  >
                    Aa
                  </button>
                  <button
                    type="button"
                    onClick={() => setIsRegex((v) => !v)}
                    title={t("logs.full.regex")}
                    className={`flex h-6 items-center justify-center rounded-[4px] px-1.5 font-mono text-[11px] font-semibold transition-colors ${
                      isRegex
                        ? "bg-[#111111] text-white"
                        : "text-[#737373] hover:bg-[#f4f4f5] hover:text-[#111111]"
                    }`}
                  >
                    .*
                  </button>
                </div>
              </div>

              {fullLoading ? (
                <button
                  type="button"
                  onClick={handleStopSearch}
                  className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-[6px] border border-[#fecaca] bg-[#fef2f2] px-4 text-xs font-medium text-[#b91c1c] transition-colors hover:bg-[#fee2e2]"
                >
                  <Square className="h-3 w-3 fill-current" />
                  <span>{t("logs.full.stop")}</span>
                </button>
              ) : (
                <button
                  type="submit"
                  className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-[6px] bg-[#111111] px-4 text-xs font-medium text-white transition-colors hover:bg-[#262626]"
                >
                  <FileSearch className="h-3.5 w-3.5" />
                  <span>{t("logs.full.submit")}</span>
                </button>
              )}
            </div>

            {/* 第二行：统一 h-8 结构化筛选栏（起止时间范围 + 级别 + 上下文 + 上限） */}
            <div className="flex flex-wrap items-center gap-2">
              <DateTimeRangePicker
                value={{
                  startDate: fullStartDate,
                  startTime,
                  endDate: fullEndDate,
                  endTime,
                }}
                onChange={(next) => {
                  setFullStartDate(next.startDate);
                  setFullEndDate(next.endDate);
                  setStartTime(next.startTime || "00:00:00");
                  setEndTime(next.endTime || "23:59:59");
                }}
              />

              <CompactSelect
                prefix={t("logs.full.level")}
                value={fullLevel}
                options={levelSelectOptions}
                onChange={setFullLevel}
                minMenuWidth={116}
              />

              <CompactSelect
                prefix={t("logs.full.context")}
                value={contextLines}
                options={contextSelectOptions}
                onChange={setContextLines}
                minMenuWidth={108}
              />

              <CompactSelect
                prefix={t("logs.full.limit")}
                value={fullLimit}
                options={limitSelectOptions}
                onChange={setFullLimit}
                minMenuWidth={104}
              />

              {/* 极简排序分段切换：最新优先 / 最早优先 */}
              <div
                role="group"
                aria-label="日志排序方式"
                className="ml-auto inline-flex h-8 items-center rounded-[6px] border border-[#dfdfdf] bg-white p-0.5"
              >
                <button
                  type="button"
                  onClick={() => handleOrderSwitch("desc")}
                  title={t("logs.full.orderDescHint")}
                  className={`inline-flex h-[26px] items-center gap-1 rounded-[4px] px-2 text-xs leading-none transition-colors ${
                    fullOrder === "desc"
                      ? "bg-[#111111] font-medium text-white"
                      : "text-[#525252] hover:text-[#111111]"
                  }`}
                >
                  <ArrowDownWideNarrow className="h-3 w-3 shrink-0" />
                  <span>{t("logs.full.orderDesc")}</span>
                </button>
                <button
                  type="button"
                  onClick={() => handleOrderSwitch("asc")}
                  title={t("logs.full.orderAscHint")}
                  className={`inline-flex h-[26px] items-center gap-1 rounded-[4px] px-2 text-xs leading-none transition-colors ${
                    fullOrder === "asc"
                      ? "bg-[#111111] font-medium text-white"
                      : "text-[#525252] hover:text-[#111111]"
                  }`}
                >
                  <ArrowUpNarrowWide className="h-3 w-3 shrink-0" />
                  <span>{t("logs.full.orderAsc")}</span>
                </button>
              </div>
            </div>
          </form>

          {fullError && (
            <div className="rounded-[8px] border border-[#fecaca] bg-[#fef2f2] px-3.5 py-2.5 text-xs text-[#b91c1c]">
              {fullError}
            </div>
          )}

          {/* 大文件分段续扫实时进度条 */}
          {fullLoading && (
            <div className="space-y-1.5 rounded-[8px] border border-[#e5e5e5] bg-[#fafafa] px-3.5 py-2.5">
              <div className="flex items-center justify-between text-xs text-[#525252]">
                <span className="inline-flex items-center gap-2">
                  <RefreshCw className="h-3.5 w-3.5 animate-spin text-[#16a34a]" />
                  <span>
                    {t("logs.full.chunkProgress")}
                    {scanChunksDone > 0 ? ` (#${scanChunksDone + 1})` : ""}
                    {fullResult
                      ? ` · ${t("logs.full.scanned")} ${formatBytes(fullResult.scanned_bytes)} / ${formatBytes(
                          Math.max(
                            fullResult.scanned_bytes,
                            (fullResult.scan_end_offset || fullResult.file_size_bytes) -
                              (fullResult.scan_start_offset || 0)
                          )
                        )}`
                      : ""}
                  </span>
                </span>
                {fullResult && (
                  <span className="tabular-nums font-medium text-[#111111]">
                    {(() => {
                      const sStart = fullResult.scan_start_offset || 0;
                      const sEnd = fullResult.scan_end_offset || fullResult.file_size_bytes;
                      const span = sEnd - sStart;
                      if (span <= 0) return "0%";
                      const done =
                        fullOrder === "desc"
                          ? Math.max(0, sEnd - fullResult.next_offset)
                          : Math.max(0, fullResult.next_offset - sStart);
                      return `${Math.min(99, Math.round((done / span) * 100))}%`;
                    })()}
                  </span>
                )}
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#e5e5e5]">
                {fullResult ? (
                  <div
                    className="h-full rounded-full bg-[#3ecf8e] transition-all duration-300"
                    style={{
                      width: `${(() => {
                        const sStart = fullResult.scan_start_offset || 0;
                        const sEnd = fullResult.scan_end_offset || fullResult.file_size_bytes;
                        const span = sEnd - sStart;
                        if (span <= 0) return 15;
                        const done =
                          fullOrder === "desc"
                            ? Math.max(0, sEnd - fullResult.next_offset)
                            : Math.max(0, fullResult.next_offset - sStart);
                        return Math.max(8, Math.min(99, Math.round((done / span) * 100)));
                      })()}%`,
                    }}
                  />
                ) : (
                  <div className="h-full w-1/3 animate-pulse rounded-full bg-[#3ecf8e]" />
                )}
              </div>
            </div>
          )}

          {/* 等价命令预览（按需展开） */}
          {fullResult && showCmd && fullResult.command_preview && (
            <div className="rounded-[8px] border border-[#262626] bg-[#141414] p-2.5 text-xs text-[#d4d4d4]">
              <div className="mb-1.5 flex items-center justify-between text-[11px] text-[#8c8c8c]">
                <span className="inline-flex items-center gap-1">
                  <Terminal className="h-3 w-3" />
                  {t("logs.full.command")}
                </span>
                <button
                  type="button"
                  onClick={handleCopyCommand}
                  className="inline-flex items-center gap-1 rounded-[4px] border border-[#333333] bg-[#1f1f1f] px-2 py-0.5 text-[11px] text-[#d4d4d4] hover:border-[#525252] hover:text-white"
                >
                  {copiedCmd ? (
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
              <pre className="whitespace-pre-wrap break-words overflow-x-hidden font-mono text-[11.5px] leading-[1.5] text-[#6ee7b7] [overflow-wrap:anywhere]">
                {fullResult.command_preview}
              </pre>
            </div>
          )}

          {/* 截断 / 手动停止 / 可继续续扫提示 */}
          {!fullLoading &&
            fullResult &&
            (scanStoppedByUser || scanHitBudget || fullResult.truncated) && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-[6px] border border-[#fde68a] bg-[#fffbeb] px-3 py-2 text-xs text-[#92400e]">
                <span>
                  {scanStoppedByUser
                    ? t("logs.full.stoppedNotice")
                    : scanHitBudget
                      ? t("logs.full.maxBudgetNotice")
                      : truncatedText(fullResult.truncated_reason)}
                </span>
                {!fullResult.completed &&
                  (fullOrder === "desc"
                    ? fullResult.next_offset > (fullResult.scan_start_offset || 0)
                    : fullResult.next_offset > 0 &&
                      fullResult.next_offset <
                        (fullResult.scan_end_offset || fullResult.file_size_bytes)) &&
                  fullResult.entries.length < fullLimit && (
                    <button
                      type="button"
                      onClick={() => runChunkedFullSearch(true)}
                      className="inline-flex items-center gap-1 rounded-[5px] border border-[#d97706] bg-white px-2.5 py-1 text-[11px] font-medium text-[#92400e] transition-colors hover:bg-[#fef3c7]"
                    >
                      <Play className="h-3 w-3 fill-current" />
                      <span>{t("logs.full.resume")}</span>
                    </button>
                  )}
              </div>
            )}

          {/* 全文检索深色终端结果画布 */}
          <div className="overflow-hidden rounded-[10px] border border-[#262626] bg-[#141414] text-[#e5e5e5]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#262626] bg-[#1c1c1c] px-3.5 py-2 text-xs text-[#a3a3a3]">
              <div className="flex flex-wrap items-center gap-2 font-mono">
                <span className="h-2 w-2 rounded-full bg-[#3ecf8e]" />
                <span className="text-[#e5e5e5]">{fullResult?.source_file || primarySource}</span>
                {fullResult && (
                  <>
                    <span className="text-[#525252]">·</span>
                    <span className="tabular-nums">
                      {t("logs.full.fileSize")} {formatBytes(fullResult.file_size_bytes)}
                    </span>
                    <span className="text-[#525252]">·</span>
                    <span className="tabular-nums">
                      {t("logs.full.scanned")} {formatBytes(fullResult.scanned_bytes)}
                    </span>
                    <span className="text-[#525252]">·</span>
                    <span className="tabular-nums">{fullResult.duration_ms} ms</span>
                    {fullResult.seek_used && (
                      <span className="rounded-[4px] border border-[#14532d] bg-[#052e16] px-1.5 py-0 text-[10px] text-[#6ee7b7]">
                        {t("logs.full.seekUsed")}
                      </span>
                    )}
                    {fullResult.execution_mode === "mock" && (
                      <span className="rounded-[4px] border border-[#3f3f46] bg-[#27272a] px-1.5 py-0 text-[10px] text-[#d4d4d8]">
                        {t("logs.full.mockMode")}
                      </span>
                    )}
                  </>
                )}
              </div>

              <div className="flex items-center gap-2">
                {fullResult && (
                  <>
                    <button
                      type="button"
                      onClick={() => setShowCmd((v) => !v)}
                      className="inline-flex items-center gap-1 rounded-[4px] border border-[#333333] bg-[#262626] px-2 py-0.5 text-[11px] text-[#d4d4d4] hover:border-[#525252] hover:text-white"
                    >
                      <Terminal className="h-3 w-3" />
                      <span>{t("logs.full.command")}</span>
                    </button>
                    {fullResult.entries.length > 0 && (
                      <button
                        type="button"
                        onClick={handleExportTxt}
                        className="inline-flex items-center gap-1 rounded-[4px] border border-[#333333] bg-[#262626] px-2 py-0.5 text-[11px] text-[#d4d4d4] hover:border-[#525252] hover:text-white"
                      >
                        <Download className="h-3 w-3" />
                        <span>{t("logs.full.export")}</span>
                      </button>
                    )}
                    <span className="tabular-nums text-[#e5e5e5]">
                      {fullResult.total_matched} {t("logs.total")}
                    </span>
                  </>
                )}
              </div>
            </div>

            {fullLoading && !fullResult ? (
              <div className="py-16 text-center text-xs text-[#8c8c8c]">{t("logs.full.searching")}</div>
            ) : !fullResult ? (
              <div className="flex flex-col items-center justify-center gap-2.5 px-6 py-16 text-center">
                <div className="flex h-10 w-10 items-center justify-center rounded-full border border-[#2a2a2a] bg-[#1c1c1c] text-[#737373]">
                  <FileSearch className="h-4 w-4" />
                </div>
                <p className="max-w-md text-xs leading-relaxed text-[#8c8c8c]">
                  {t("logs.full.emptyGuide")}
                </p>
              </div>
            ) : fullResult.entries.length === 0 ? (
              <div className="py-16 text-center text-xs text-[#8c8c8c]">
                {fullLoading ? t("logs.full.searching") : t("logs.full.noMatches")}
              </div>
            ) : (
              <div className="max-h-[calc(100vh-340px)] divide-y divide-[#202020] overflow-x-hidden overflow-y-auto font-mono text-[12px] leading-[1.55]">
                {fullResult.entries.map((entry: FullLogSearchMatch, idx: number) => {
                  const rowKey = `full-${entry.byte_offset}-${idx}`;
                  const hasStack = Boolean(entry.stack_trace);
                  const isExpanded = Boolean(expandedIds[rowKey]);
                  const hasContext =
                    Boolean(entry.context_before?.length) || Boolean(entry.context_after?.length);
                  const fullCopyText = entry.stack_trace
                    ? `${entry.message}\n${entry.stack_trace}`
                    : entry.message;
                  return (
                    <div key={rowKey} className="group relative transition-colors hover:bg-[#1a1a1a]">
                      {entry.context_before && entry.context_before.length > 0 && (
                        <div className="border-b border-[#1d1d1d] bg-[#101010] px-3.5 py-1.5 text-[11px] text-[#737373]">
                          {entry.context_before.map((line, i) => (
                            <div
                              key={i}
                              className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
                            >
                              {line}
                            </div>
                          ))}
                        </div>
                      )}

                      <div
                        className={`relative px-3.5 py-2.5 ${
                          hasContext ? "border-l-2 border-l-[#3ecf8e]" : ""
                        }`}
                      >
                        <div className="flex min-w-0 items-start gap-2.5">
                          <span className="shrink-0 tabular-nums text-[#737373]">
                            {formatLogTime(entry.logged_at, true)}
                          </span>
                          <span
                            className={`shrink-0 rounded-[4px] border px-1.5 py-0 text-[10px] font-semibold leading-[18px] ${
                              LEVEL_STYLES[entry.level] ?? LEVEL_STYLES.INFO
                            }`}
                          >
                            {entry.level}
                          </span>
                          <div className="min-w-0 flex-1 overflow-hidden pr-6">
                            <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5">
                              {entry.logger && (
                                <span
                                  className="max-w-full truncate text-[#9ca3af]"
                                  title={entry.logger}
                                >
                                  {highlightText(
                                    entry.logger,
                                    lastExecutedKeyword,
                                    lastExecutedRegex,
                                    lastExecutedCase
                                  )}
                                </span>
                              )}
                              <span className="min-w-0 whitespace-pre-wrap break-words text-[#f5f5f5] [overflow-wrap:anywhere]">
                                {highlightText(
                                  entry.message,
                                  lastExecutedKeyword,
                                  lastExecutedRegex,
                                  lastExecutedCase
                                )}
                              </span>
                            </div>

                            {hasStack && (
                              <div className="mt-1.5 flex items-center gap-2">
                                <button
                                  type="button"
                                  onClick={() => toggleExpand(rowKey)}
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
                              </div>
                            )}

                            {hasStack && isExpanded && (
                              <pre className="mt-2 whitespace-pre-wrap break-words overflow-x-hidden rounded-[6px] border border-[#2a2a2a] border-l-2 border-l-[#ef4444] bg-[#0b0b0b] p-3 text-[11.5px] leading-[1.5] text-[#d4d4d4] [overflow-wrap:anywhere]">
                                {highlightText(
                                  entry.stack_trace,
                                  lastExecutedKeyword,
                                  lastExecutedRegex,
                                  lastExecutedCase
                                )}
                              </pre>
                            )}
                          </div>
                        </div>

                        <button
                          type="button"
                          onClick={() => handleCopyText(rowKey, fullCopyText)}
                          title={t("logs.copy")}
                          className={`absolute right-2.5 top-2 flex h-6 w-6 items-center justify-center rounded-[4px] border border-[#333333] bg-[#1f1f1f] text-[#a3a3a3] transition-opacity hover:border-[#525252] hover:text-white ${
                            copiedKey === rowKey ? "opacity-100" : "opacity-0 group-hover:opacity-100"
                          }`}
                        >
                          {copiedKey === rowKey ? (
                            <Check className="h-3 w-3 text-[#3ecf8e]" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                        </button>
                      </div>

                      {entry.context_after && entry.context_after.length > 0 && (
                        <div className="border-t border-[#1d1d1d] bg-[#101010] px-3.5 py-1.5 text-[11px] text-[#737373]">
                          {entry.context_after.map((line, i) => (
                            <div
                              key={i}
                              className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
                            >
                              {line}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
