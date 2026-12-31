import React, { useEffect, useMemo, useRef, useState } from "react";
import { Calendar, ChevronLeft, ChevronRight, X } from "lucide-react";

interface DatePickerProps {
  value: string; // YYYY-MM-DD 或 ""（不限日期）
  placeholder?: string;
  onChange: (next: string) => void;
}

const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];

function formatYMD(y: number, mZero: number, d: number): string {
  return `${y}-${String(mZero + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function localOffsetDate(daysDelta: number): string {
  const d = new Date();
  d.setDate(d.getDate() + daysDelta);
  return formatYMD(d.getFullYear(), d.getMonth(), d.getDate());
}

function parseYMD(raw: string): { y: number; m: number; d: number } | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec((raw || "").trim());
  if (!match) return null;
  const y = Number(match[1]);
  const m = Number(match[2]) - 1;
  const d = Number(match[3]);
  if (m < 0 || m > 11 || d < 1 || d > 31) return null;
  return { y, m, d };
}

interface DayCell {
  ymd: string;
  day: number;
  inCurrentMonth: boolean;
}

function buildCalendarGrid(year: number, monthZero: number): DayCell[] {
  const firstDay = new Date(year, monthZero, 1);
  // 周一为一周第一天（0=周一 ... 6=周日）
  const startWeekday = (firstDay.getDay() + 6) % 7;
  const daysInMonth = new Date(year, monthZero + 1, 0).getDate();
  const prevMonthDays = new Date(year, monthZero, 0).getDate();

  const cells: DayCell[] = [];

  for (let i = startWeekday - 1; i >= 0; i--) {
    const d = prevMonthDays - i;
    const prevDate = new Date(year, monthZero - 1, d);
    cells.push({
      ymd: formatYMD(prevDate.getFullYear(), prevDate.getMonth(), prevDate.getDate()),
      day: d,
      inCurrentMonth: false,
    });
  }

  for (let d = 1; d <= daysInMonth; d++) {
    cells.push({
      ymd: formatYMD(year, monthZero, d),
      day: d,
      inCurrentMonth: true,
    });
  }

  let nextDay = 1;
  while (cells.length < 42) {
    const nextDate = new Date(year, monthZero + 1, nextDay);
    cells.push({
      ymd: formatYMD(nextDate.getFullYear(), nextDate.getMonth(), nextDate.getDate()),
      day: nextDay,
      inCurrentMonth: false,
    });
    nextDay++;
  }

  return cells;
}

export const DatePicker: React.FC<DatePickerProps> = ({
  value,
  placeholder = "不限日期",
  onChange,
}) => {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const todayYMD = useMemo(() => localOffsetDate(0), []);

  const initialYM = useMemo(() => {
    const parsed = parseYMD(value);
    if (parsed) return { year: parsed.y, month: parsed.m };
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() };
  }, [value]);

  const [viewYear, setViewYear] = useState(initialYM.year);
  const [viewMonth, setViewMonth] = useState(initialYM.month);

  useEffect(() => {
    if (open) {
      setViewYear(initialYM.year);
      setViewMonth(initialYM.month);
    }
  }, [open, initialYM.year, initialYM.month]);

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

  const grid = useMemo(() => buildCalendarGrid(viewYear, viewMonth), [viewYear, viewMonth]);

  const shiftMonth = (delta: number) => {
    const next = new Date(viewYear, viewMonth + delta, 1);
    setViewYear(next.getFullYear());
    setViewMonth(next.getMonth());
  };

  const presets = [
    { label: "今天", val: localOffsetDate(0) },
    { label: "昨天", val: localOffsetDate(-1) },
    { label: "前天", val: localOffsetDate(-2) },
    { label: "不限", val: "" },
  ];

  return (
    <div ref={containerRef} className="relative inline-flex items-center">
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
        <span
          className={`leading-none ${
            value ? "font-mono tabular-nums text-[#111111]" : "text-[#8c8c8c]"
          }`}
        >
          {value || placeholder}
        </span>
        {value && (
          <span
            role="button"
            tabIndex={-1}
            aria-label="清除日期"
            onClick={(e) => {
              e.stopPropagation();
              onChange("");
            }}
            className="ml-0.5 rounded p-0.5 text-[#a3a3a3] transition-colors hover:bg-[#f4f4f5] hover:text-[#111111]"
          >
            <X className="h-3 w-3" />
          </span>
        )}
      </button>

      {open && (
        <div className="absolute left-0 top-[calc(100%+6px)] z-50 w-[264px] overflow-hidden rounded-[10px] border border-[#e5e5e5] bg-white shadow-[0_12px_32px_rgba(0,0,0,0.12)]">
          {/* 快捷日期预设 */}
          <div className="flex items-center gap-1 border-b border-[#f0f0f0] bg-[#fafafa] px-2.5 py-2">
            {presets.map((p) => {
              const active = value === p.val;
              return (
                <button
                  key={p.label}
                  type="button"
                  onClick={() => {
                    onChange(p.val);
                    setOpen(false);
                  }}
                  className={`flex-1 rounded-[5px] py-1 text-[11px] leading-none transition-colors ${
                    active
                      ? "bg-[#111111] font-medium text-white"
                      : "border border-[#e5e5e5] bg-white text-[#525252] hover:border-[#111111] hover:text-[#111111]"
                  }`}
                >
                  {p.label}
                </button>
              );
            })}
          </div>

          {/* 年月导航头 */}
          <div className="flex items-center justify-between px-2.5 py-2">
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

          {/* 星期表头 */}
          <div className="grid grid-cols-7 px-2 pb-1 text-center text-[10px] font-medium text-[#8c8c8c]">
            {WEEKDAYS.map((w) => (
              <div key={w} className="py-0.5">
                {w}
              </div>
            ))}
          </div>

          {/* 42 格日期网格 */}
          <div className="grid grid-cols-7 gap-0.5 px-2 pb-2.5">
            {grid.map((cell) => {
              const isSelected = value === cell.ymd;
              const isToday = cell.ymd === todayYMD;
              const isFuture = cell.ymd > todayYMD;
              return (
                <button
                  key={cell.ymd}
                  type="button"
                  onClick={() => {
                    onChange(cell.ymd);
                    setOpen(false);
                  }}
                  className={`flex h-7 w-full items-center justify-center rounded-[6px] text-xs tabular-nums transition-colors ${
                    isSelected
                      ? "bg-[#111111] font-medium text-white"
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
      )}
    </div>
  );
};
