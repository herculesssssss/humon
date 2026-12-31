import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Calendar, ChevronLeft, ChevronRight, Clock, X } from "lucide-react";

export interface DateTimeRangeValue {
  startDate: string; // YYYY-MM-DD 或 ""（不限）
  startTime: string; // HH:MM:SS 或 ""
  endDate: string; // YYYY-MM-DD 或 ""
  endTime: string; // HH:MM:SS 或 ""
}

interface DateTimeRangePickerProps {
  value: DateTimeRangeValue;
  placeholder?: string;
  onChange: (next: DateTimeRangeValue) => void;
}

const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];
const HOURS = Array.from({ length: 24 }, (_, i) => String(i).padStart(2, "0"));
const MINUTES = Array.from({ length: 60 }, (_, i) => String(i).padStart(2, "0"));
const SECONDS = Array.from({ length: 60 }, (_, i) => String(i).padStart(2, "0"));

function formatYMD(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function formatHMS(d: Date): string {
  return [
    String(d.getHours()).padStart(2, "0"),
    String(d.getMinutes()).padStart(2, "0"),
    String(d.getSeconds()).padStart(2, "0"),
  ].join(":");
}

function offsetDateYMD(daysDelta: number): string {
  const d = new Date();
  d.setDate(d.getDate() + daysDelta);
  return formatYMD(d);
}

function parseYMD(raw: string): { y: number; m: number; d: number } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec((raw || "").trim());
  if (!m) return null;
  const y = Number(m[1]);
  const mo = Number(m[2]) - 1;
  const day = Number(m[3]);
  if (mo < 0 || mo > 11 || day < 1 || day > 31) return null;
  return { y, m: mo, d: day };
}

function parseTimeParts(val: string, fallback: [string, string, string]): [string, string, string] {
  const m = /^(\d{2}):(\d{2})(?::(\d{2}))?$/.exec((val || "").trim());
  if (!m) return fallback;
  const h = Math.min(23, Number(m[1]));
  const min = Math.min(59, Number(m[2]));
  const sec = m[3] !== undefined ? Math.min(59, Number(m[3])) : Number(fallback[2]);
  return [
    String(h).padStart(2, "0"),
    String(min).padStart(2, "0"),
    String(sec).padStart(2, "0"),
  ];
}

function normalizeTypedTime(raw: string, isEnd: boolean): string | null {
  const m = /^(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$/.exec(raw.trim());
  if (!m) return null;
  const h = Number(m[1]);
  const min = Number(m[2]);
  const sec = m[3] !== undefined ? Number(m[3]) : isEnd ? 59 : 0;
  if (h < 0 || h > 23 || min < 0 || min > 59 || sec < 0 || sec > 59) return null;
  return `${String(h).padStart(2, "0")}:${String(min).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}

interface DayCell {
  ymd: string;
  day: number;
  inCurrentMonth: boolean;
}

function buildCalendarGrid(year: number, monthZero: number): DayCell[] {
  const firstDay = new Date(year, monthZero, 1);
  const startWeekday = (firstDay.getDay() + 6) % 7;
  const daysInMonth = new Date(year, monthZero + 1, 0).getDate();
  const prevMonthDays = new Date(year, monthZero, 0).getDate();
  const cells: DayCell[] = [];

  for (let i = startWeekday - 1; i >= 0; i--) {
    const d = prevMonthDays - i;
    cells.push({
      ymd: formatYMD(new Date(year, monthZero - 1, d)),
      day: d,
      inCurrentMonth: false,
    });
  }
  for (let d = 1; d <= daysInMonth; d++) {
    cells.push({
      ymd: formatYMD(new Date(year, monthZero, d)),
      day: d,
      inCurrentMonth: true,
    });
  }
  let nextDay = 1;
  while (cells.length < 42) {
    cells.push({
      ymd: formatYMD(new Date(year, monthZero + 1, nextDay)),
      day: nextDay,
      inCurrentMonth: false,
    });
    nextDay++;
  }
  return cells;
}

function shortDate(ymd: string, currentYear: string): string {
  if (!ymd) return "";
  return ymd.startsWith(currentYear + "-") ? ymd.slice(5) : ymd;
}

export const DateTimeRangePicker: React.FC<DateTimeRangePickerProps> = ({
  value,
  placeholder = "不限时间",
  onChange,
}) => {
  const [open, setOpen] = useState(false);
  const [activeView, setActiveView] = useState<"calendar" | "start_time" | "end_time">("calendar");

  // 弹层内草稿状态（点击确定或快捷预设后生效）
  const [draftStartDate, setDraftStartDate] = useState(value.startDate);
  const [draftEndDate, setDraftEndDate] = useState(value.endDate);
  const [draftStartTime, setDraftStartTime] = useState(value.startTime || "00:00:00");
  const [draftEndTime, setDraftEndTime] = useState(value.endTime || "23:59:59");
  const [typedStartTime, setTypedStartTime] = useState(value.startTime || "00:00:00");
  const [typedEndTime, setTypedEndTime] = useState(value.endTime || "23:59:59");
  const [pickingStart, setPickingStart] = useState<string | null>(null);
  const [hoverYMD, setHoverYMD] = useState<string | null>(null);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const hourListRef = useRef<HTMLDivElement | null>(null);
  const minListRef = useRef<HTMLDivElement | null>(null);
  const secListRef = useRef<HTMLDivElement | null>(null);

  const todayYMD = useMemo(() => offsetDateYMD(0), []);
  const currentYear = todayYMD.slice(0, 4);

  const [viewYear, setViewYear] = useState(() => {
    const parsed = parseYMD(value.endDate || value.startDate);
    return parsed ? parsed.y : new Date().getFullYear();
  });
  const [viewMonth, setViewMonth] = useState(() => {
    const parsed = parseYMD(value.endDate || value.startDate);
    return parsed ? parsed.m : new Date().getMonth();
  });

  // 每次打开时用当前外部值初始化草稿
  useEffect(() => {
    if (!open) return;
    const sd = value.startDate;
    const ed = value.endDate || value.startDate;
    const st = value.startTime || "00:00:00";
    const et = value.endTime || "23:59:59";
    setDraftStartDate(sd);
    setDraftEndDate(ed);
    setDraftStartTime(st);
    setDraftEndTime(et);
    setTypedStartTime(st);
    setTypedEndTime(et);
    setPickingStart(null);
    setHoverYMD(null);
    setActiveView("calendar");
    const parsed = parseYMD(ed || sd);
    if (parsed) {
      setViewYear(parsed.y);
      setViewMonth(parsed.m);
    } else {
      const now = new Date();
      setViewYear(now.getFullYear());
      setViewMonth(now.getMonth());
    }
  }, [open, value.startDate, value.endDate, value.startTime, value.endTime]);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  const activeTimeVal = activeView === "end_time" ? draftEndTime : draftStartTime;
  const [curH, curM, curS] = parseTimeParts(
    activeTimeVal,
    activeView === "end_time" ? ["23", "59", "59"] : ["00", "00", "00"]
  );

  // 切换到时分秒选择视图时，自动滚动到当前选中项
  useEffect(() => {
    if (!open || activeView === "calendar") return;
    const scrollToIdx = (el: HTMLDivElement | null, idx: number) => {
      if (!el) return;
      const itemH = 26;
      el.scrollTop = Math.max(0, idx * itemH - itemH * 2);
    };
    scrollToIdx(hourListRef.current, Number(curH));
    scrollToIdx(minListRef.current, Number(curM));
    scrollToIdx(secListRef.current, Number(curS));
  }, [open, activeView]);

  const grid = useMemo(() => buildCalendarGrid(viewYear, viewMonth), [viewYear, viewMonth]);

  const shiftMonth = (delta: number) => {
    const next = new Date(viewYear, viewMonth + delta, 1);
    setViewYear(next.getFullYear());
    setViewMonth(next.getMonth());
  };

  const handleDayClick = (ymd: string) => {
    if (!pickingStart) {
      setPickingStart(ymd);
      setHoverYMD(ymd);
      setDraftStartDate(ymd);
      setDraftEndDate(ymd);
      return;
    }
    const [s, e] = ymd < pickingStart ? [ymd, pickingStart] : [pickingStart, ymd];
    setDraftStartDate(s);
    setDraftEndDate(e);
    setPickingStart(null);
    setHoverYMD(null);
  };

  const updateTimePart = (part: "h" | "m" | "s", val: string) => {
    const next = `${part === "h" ? val : curH}:${part === "m" ? val : curM}:${part === "s" ? val : curS}`;
    if (activeView === "end_time") {
      setDraftEndTime(next);
      setTypedEndTime(next);
    } else {
      setDraftStartTime(next);
      setTypedStartTime(next);
    }
  };

  const commitTypedTime = (side: "start" | "end") => {
    const raw = side === "start" ? typedStartTime : typedEndTime;
    const normalized = normalizeTypedTime(raw, side === "end");
    if (normalized) {
      if (side === "start") {
        setDraftStartTime(normalized);
        setTypedStartTime(normalized);
      } else {
        setDraftEndTime(normalized);
        setTypedEndTime(normalized);
      }
    } else {
      if (side === "start") setTypedStartTime(draftStartTime);
      else setTypedEndTime(draftEndTime);
    }
  };

  const applyRangeAndClose = (next: DateTimeRangeValue) => {
    onChange(next);
    setOpen(false);
  };

  const applyRecentHours = (hours: number) => {
    const now = new Date();
    const from = new Date(now.getTime() - hours * 3600 * 1000);
    applyRangeAndClose({
      startDate: formatYMD(from),
      startTime: formatHMS(from),
      endDate: formatYMD(now),
      endTime: formatHMS(now),
    });
  };

  const handleConfirm = () => {
    if (!draftStartDate && !draftEndDate) {
      applyRangeAndClose({ startDate: "", startTime: "", endDate: "", endTime: "" });
      return;
    }
    const sDate = draftStartDate || draftEndDate || todayYMD;
    const eDate = draftEndDate || sDate;
    const sTime = normalizeTypedTime(typedStartTime, false) || draftStartTime || "00:00:00";
    let eTime = normalizeTypedTime(typedEndTime, true) || draftEndTime || "23:59:59";
    if (sDate === eDate && eTime < sTime) {
      eTime = sTime;
    }
    applyRangeAndClose({
      startDate: sDate,
      startTime: sTime,
      endDate: eDate,
      endTime: eTime,
    });
  };

  const presets: Array<{ label: string; active?: boolean; onClick: () => void }> = [
    {
      label: "近 1 小时",
      onClick: () => applyRecentHours(1),
    },
    {
      label: "近 6 小时",
      onClick: () => applyRecentHours(6),
    },
    {
      label: "今天",
      active:
        !pickingStart &&
        draftStartDate === todayYMD &&
        draftEndDate === todayYMD &&
        draftStartTime === "00:00:00" &&
        draftEndTime === "23:59:59",
      onClick: () =>
        applyRangeAndClose({
          startDate: todayYMD,
          startTime: "00:00:00",
          endDate: todayYMD,
          endTime: "23:59:59",
        }),
    },
    {
      label: "昨天",
      active:
        !pickingStart &&
        draftStartDate === offsetDateYMD(-1) &&
        draftEndDate === offsetDateYMD(-1) &&
        draftStartTime === "00:00:00" &&
        draftEndTime === "23:59:59",
      onClick: () => {
        const y = offsetDateYMD(-1);
        applyRangeAndClose({
          startDate: y,
          startTime: "00:00:00",
          endDate: y,
          endTime: "23:59:59",
        });
      },
    },
    {
      label: "近 3 天",
      active:
        !pickingStart &&
        draftStartDate === offsetDateYMD(-2) &&
        draftEndDate === todayYMD &&
        draftStartTime === "00:00:00" &&
        draftEndTime === "23:59:59",
      onClick: () =>
        applyRangeAndClose({
          startDate: offsetDateYMD(-2),
          startTime: "00:00:00",
          endDate: todayYMD,
          endTime: "23:59:59",
        }),
    },
    {
      label: "近 7 天",
      active:
        !pickingStart &&
        draftStartDate === offsetDateYMD(-6) &&
        draftEndDate === todayYMD &&
        draftStartTime === "00:00:00" &&
        draftEndTime === "23:59:59",
      onClick: () =>
        applyRangeAndClose({
          startDate: offsetDateYMD(-6),
          startTime: "00:00:00",
          endDate: todayYMD,
          endTime: "23:59:59",
        }),
    },
    {
      label: "不限",
      active: !pickingStart && !draftStartDate && !draftEndDate,
      onClick: () =>
        applyRangeAndClose({ startDate: "", startTime: "", endDate: "", endTime: "" }),
    },
  ];

  // 计算日历可视化高亮范围
  let rangeStart = draftStartDate;
  let rangeEnd = draftEndDate || draftStartDate;
  if (pickingStart) {
    const previewEnd = hoverYMD || pickingStart;
    if (previewEnd < pickingStart) {
      rangeStart = previewEnd;
      rangeEnd = pickingStart;
    } else {
      rangeStart = pickingStart;
      rangeEnd = previewEnd;
    }
  }

  const hasValue = Boolean(value.startDate || value.endDate);
  const startLabel = hasValue
    ? `${shortDate(value.startDate || value.endDate, currentYear)} ${value.startTime || "00:00:00"}`
    : "";
  const endLabel = hasValue
    ? `${shortDate(value.endDate || value.startDate, currentYear)} ${value.endTime || "23:59:59"}`
    : "";

  return (
    <div ref={containerRef} className="relative inline-flex items-center">
      {/* 统一无歧义起止时间触发器：MM-DD HH:mm:ss → MM-DD HH:mm:ss */}
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex h-8 items-center gap-1.5 rounded-[6px] border px-2.5 text-xs transition-colors ${
          open
            ? "border-[#111111] bg-white text-[#111111]"
            : "border-[#dfdfdf] bg-white text-[#111111] hover:border-[#b5b5b5]"
        }`}
      >
        <Calendar className="h-3.5 w-3.5 shrink-0 text-[#8c8c8c]" />
        {hasValue ? (
          <span className="inline-flex items-center gap-1.5 font-mono leading-none tabular-nums text-[#111111]">
            <span>{startLabel}</span>
            <ArrowRight className="h-3 w-3 shrink-0 text-[#a3a3a3]" />
            <span>{endLabel}</span>
          </span>
        ) : (
          <span className="leading-none text-[#8c8c8c]">{placeholder}</span>
        )}
        {hasValue && (
          <span
            role="button"
            tabIndex={-1}
            aria-label="清除时间范围"
            onClick={(e) => {
              e.stopPropagation();
              onChange({ startDate: "", startTime: "", endDate: "", endTime: "" });
            }}
            className="ml-0.5 rounded p-0.5 text-[#a3a3a3] transition-colors hover:bg-[#f4f4f5] hover:text-[#111111]"
          >
            <X className="h-3 w-3" />
          </span>
        )}
      </button>

      {/* Grafana / 阿里云 SLS 风格左快捷 + 右精确起止弹层 */}
      {open && (
        <div className="absolute left-0 top-[calc(100%+6px)] z-50 flex w-[412px] max-w-[calc(100vw-32px)] overflow-hidden rounded-[10px] border border-[#e5e5e5] bg-white shadow-[0_14px_36px_rgba(0,0,0,0.14)]">
          {/* 左侧快捷预设栏 */}
          <div className="flex w-[92px] shrink-0 flex-col gap-1 border-r border-[#f0f0f0] bg-[#fafafa] p-2">
            <div className="px-1.5 pb-1 text-[10px] font-medium text-[#8c8c8c]">快捷范围</div>
            {presets.map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={p.onClick}
                className={`w-full rounded-[5px] px-2 py-1.5 text-left text-xs leading-none transition-colors ${
                  p.active
                    ? "bg-[#111111] font-medium text-white"
                    : "text-[#525252] hover:bg-[#ececec] hover:text-[#111111]"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>

          {/* 右侧精确自定义区 */}
          <div className="flex min-w-0 flex-1 flex-col">
            {/* 顶部配对展示：开始日期+时间 / 结束日期+时间 */}
            <div className="space-y-1.5 border-b border-[#f0f0f0] bg-[#fafafa] px-3 py-2.5">
              {/* 开始行 */}
              <div className="flex items-center gap-2">
                <span className="w-7 shrink-0 text-[11px] font-medium text-[#737373]">开始</span>
                <button
                  type="button"
                  onClick={() => setActiveView("calendar")}
                  className={`flex h-7 flex-1 items-center justify-center rounded-[5px] border px-2 font-mono text-xs tabular-nums transition-colors ${
                    activeView === "calendar"
                      ? "border-[#111111] bg-white font-medium text-[#111111]"
                      : "border-[#dfdfdf] bg-white text-[#525252] hover:border-[#b5b5b5]"
                  }`}
                >
                  {draftStartDate || "选择日期"}
                </button>
                <div
                  className={`inline-flex h-7 w-[96px] items-center gap-1 rounded-[5px] border px-1.5 font-mono text-xs tabular-nums transition-colors ${
                    activeView === "start_time"
                      ? "border-[#111111] bg-white text-[#111111]"
                      : "border-[#dfdfdf] bg-white text-[#525252] hover:border-[#b5b5b5]"
                  }`}
                >
                  <Clock className="h-3 w-3 shrink-0 text-[#a3a3a3]" />
                  <input
                    type="text"
                    value={typedStartTime}
                    onFocus={() => setActiveView("start_time")}
                    onChange={(e) => setTypedStartTime(e.target.value)}
                    onBlur={() => commitTypedTime("start")}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        commitTypedTime("start");
                        handleConfirm();
                      }
                    }}
                    aria-label="开始时间"
                    className="w-full bg-transparent text-center leading-none outline-none"
                  />
                </div>
              </div>

              {/* 结束行 */}
              <div className="flex items-center gap-2">
                <span className="w-7 shrink-0 text-[11px] font-medium text-[#737373]">结束</span>
                <button
                  type="button"
                  onClick={() => setActiveView("calendar")}
                  className={`flex h-7 flex-1 items-center justify-center rounded-[5px] border px-2 font-mono text-xs tabular-nums transition-colors ${
                    activeView === "calendar"
                      ? "border-[#111111] bg-white font-medium text-[#111111]"
                      : "border-[#dfdfdf] bg-white text-[#525252] hover:border-[#b5b5b5]"
                  }`}
                >
                  {draftEndDate || draftStartDate || "选择日期"}
                </button>
                <div
                  className={`inline-flex h-7 w-[96px] items-center gap-1 rounded-[5px] border px-1.5 font-mono text-xs tabular-nums transition-colors ${
                    activeView === "end_time"
                      ? "border-[#111111] bg-white text-[#111111]"
                      : "border-[#dfdfdf] bg-white text-[#525252] hover:border-[#b5b5b5]"
                  }`}
                >
                  <Clock className="h-3 w-3 shrink-0 text-[#a3a3a3]" />
                  <input
                    type="text"
                    value={typedEndTime}
                    onFocus={() => setActiveView("end_time")}
                    onChange={(e) => setTypedEndTime(e.target.value)}
                    onBlur={() => commitTypedTime("end")}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        commitTypedTime("end");
                        handleConfirm();
                      }
                    }}
                    aria-label="结束时间"
                    className="w-full bg-transparent text-center leading-none outline-none"
                  />
                </div>
              </div>
            </div>

            {/* 中间交互区：默认日历网格；点击时间输入框切换为时分秒选择 */}
            {activeView === "calendar" ? (
              <div className="px-2.5 pb-2 pt-1.5">
                <div className="flex items-center justify-between px-0.5 pb-1.5">
                  <button
                    type="button"
                    onClick={() => shiftMonth(-1)}
                    className="flex h-6 w-6 items-center justify-center rounded-[5px] text-[#525252] transition-colors hover:bg-[#f4f4f5] hover:text-[#111111]"
                    aria-label="上个月"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                  </button>
                  <span className="text-xs font-semibold tabular-nums text-[#111111]">
                    {viewYear} 年 {String(viewMonth + 1).padStart(2, "0")} 月
                  </span>
                  <button
                    type="button"
                    onClick={() => shiftMonth(1)}
                    className="flex h-6 w-6 items-center justify-center rounded-[5px] text-[#525252] transition-colors hover:bg-[#f4f4f5] hover:text-[#111111]"
                    aria-label="下个月"
                  >
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>

                <div className="grid grid-cols-7 pb-1 text-center text-[10px] font-medium text-[#8c8c8c]">
                  {WEEKDAYS.map((w) => (
                    <div key={w} className="py-0.5">
                      {w}
                    </div>
                  ))}
                </div>

                <div
                  className="grid grid-cols-7 gap-y-0.5"
                  onMouseLeave={() => {
                    if (pickingStart) setHoverYMD(pickingStart);
                  }}
                >
                  {grid.map((cell) => {
                    const hasRange = Boolean(rangeStart && rangeEnd);
                    const isStart = hasRange && cell.ymd === rangeStart;
                    const isEnd = hasRange && cell.ymd === rangeEnd;
                    const isSingle = isStart && isEnd;
                    const isInBetween = hasRange && cell.ymd > rangeStart && cell.ymd < rangeEnd;
                    const isToday = cell.ymd === todayYMD;
                    const isFuture = cell.ymd > todayYMD;

                    let shape = "rounded-[6px]";
                    if (!isSingle && isStart) shape = "rounded-l-[6px] rounded-r-none";
                    else if (!isSingle && isEnd) shape = "rounded-r-[6px] rounded-l-none";
                    else if (isInBetween) shape = "rounded-none";

                    return (
                      <button
                        key={cell.ymd}
                        type="button"
                        onClick={() => handleDayClick(cell.ymd)}
                        onMouseEnter={() => {
                          if (pickingStart) setHoverYMD(cell.ymd);
                        }}
                        className={`flex h-7 w-full items-center justify-center text-xs tabular-nums transition-colors ${shape} ${
                          isStart || isEnd
                            ? "bg-[#111111] font-medium text-white"
                            : isInBetween
                              ? "bg-[#ececec] font-medium text-[#111111] hover:bg-[#e2e2e2]"
                              : isToday
                                ? "font-semibold text-[#111111] ring-1 ring-inset ring-[#3ecf8e] hover:bg-[#f0fdf4]"
                                : !cell.inCurrentMonth
                                  ? "text-[#c4c4c4] hover:bg-[#f4f4f5] hover:text-[#525252]"
                                  : isFuture
                                    ? "text-[#a3a3a3] hover:bg-[#f4f4f5]"
                                    : "text-[#262626] hover:bg-[#f4f4f5]"
                        }`}
                      >
                        {cell.day}
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : (
              <div className="flex flex-col">
                <div className="flex items-center justify-between border-b border-[#f5f5f5] px-3 py-1.5 text-[11px]">
                  <span className="font-medium text-[#525252]">
                    {activeView === "start_time" ? "选择开始时间" : "选择结束时间"}
                  </span>
                  <button
                    type="button"
                    onClick={() => setActiveView("calendar")}
                    className="text-[#6b7280] transition-colors hover:text-[#111111]"
                  >
                    返回日历
                  </button>
                </div>
                <div className="grid grid-cols-3 divide-x divide-[#f0f0f0]">
                  {[
                    { label: "时", list: HOURS, current: curH, part: "h" as const, ref: hourListRef },
                    { label: "分", list: MINUTES, current: curM, part: "m" as const, ref: minListRef },
                    { label: "秒", list: SECONDS, current: curS, part: "s" as const, ref: secListRef },
                  ].map((col) => (
                    <div key={col.label} className="flex flex-col">
                      <div className="border-b border-[#f5f5f5] py-1 text-center text-[10px] font-medium text-[#8c8c8c]">
                        {col.label}
                      </div>
                      <div
                        ref={col.ref}
                        className="h-[176px] overflow-y-auto px-1.5 py-1 [scrollbar-width:thin]"
                      >
                        {col.list.map((val) => {
                          const selected = val === col.current;
                          return (
                            <button
                              key={val}
                              type="button"
                              onClick={() => updateTimePart(col.part, val)}
                              className={`mb-0.5 flex h-[26px] w-full items-center justify-center rounded-[5px] font-mono text-xs tabular-nums transition-colors ${
                                selected
                                  ? "bg-[#111111] font-medium text-white"
                                  : "text-[#525252] hover:bg-[#f4f4f5] hover:text-[#111111]"
                              }`}
                            >
                              {val}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* 底部确认栏 */}
            <div className="mt-auto flex items-center justify-between border-t border-[#f0f0f0] bg-[#fafafa] px-3 py-2">
              <span className="text-[11px] text-[#8c8c8c]">
                {pickingStart
                  ? `已选起点 ${pickingStart.slice(5)}，再点结束日`
                  : activeView === "calendar"
                    ? "点击起止日或时间微调"
                    : "支持直接输入 HH:MM:SS"}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  className="rounded-[5px] border border-[#e5e5e5] bg-white px-2.5 py-1 text-[11px] text-[#525252] transition-colors hover:border-[#111111] hover:text-[#111111]"
                >
                  取消
                </button>
                <button
                  type="button"
                  onClick={handleConfirm}
                  className="rounded-[5px] bg-[#111111] px-2.5 py-1 text-[11px] font-medium text-white transition-colors hover:bg-[#262626]"
                >
                  确定
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
