import React, { useEffect, useRef, useState } from "react";
import { Clock } from "lucide-react";

interface TimeRangePickerProps {
  startTime: string;
  endTime: string;
  disabled?: boolean;
  onChange: (start: string, end: string) => void;
}

const HOURS = Array.from({ length: 24 }, (_, i) => String(i).padStart(2, "0"));
const MINUTES = Array.from({ length: 60 }, (_, i) => String(i).padStart(2, "0"));
const SECONDS = Array.from({ length: 60 }, (_, i) => String(i).padStart(2, "0"));

function parseParts(val: string, fallback: [string, string, string]): [string, string, string] {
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
  const s = raw.trim();
  const m = /^(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$/.exec(s);
  if (!m) return null;
  const h = Number(m[1]);
  const min = Number(m[2]);
  const sec = m[3] !== undefined ? Number(m[3]) : isEnd ? 59 : 0;
  if (h < 0 || h > 23 || min < 0 || min > 59 || sec < 0 || sec > 59) return null;
  return `${String(h).padStart(2, "0")}:${String(min).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}

function formatHHMMSS(d: Date): string {
  return [
    String(d.getHours()).padStart(2, "0"),
    String(d.getMinutes()).padStart(2, "0"),
    String(d.getSeconds()).padStart(2, "0"),
  ].join(":");
}

export const TimeRangePicker: React.FC<TimeRangePickerProps> = ({
  startTime,
  endTime,
  disabled = false,
  onChange,
}) => {
  const [open, setOpen] = useState(false);
  const [activeSide, setActiveSide] = useState<"start" | "end">("start");
  const [draftStart, setDraftStart] = useState(startTime);
  const [draftEnd, setDraftEnd] = useState(endTime);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const hourListRef = useRef<HTMLDivElement | null>(null);
  const minListRef = useRef<HTMLDivElement | null>(null);
  const secListRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setDraftStart(startTime);
  }, [startTime]);

  useEffect(() => {
    setDraftEnd(endTime);
  }, [endTime]);

  useEffect(() => {
    if (disabled && open) setOpen(false);
  }, [disabled, open]);

  // 点击外部或按 Escape 关闭弹层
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

  const currentVal = activeSide === "start" ? startTime : endTime;
  const [curH, curM, curS] = parseParts(
    currentVal,
    activeSide === "start" ? ["00", "00", "00"] : ["23", "59", "59"]
  );

  // 打开或切换开始/结束侧时，将当前选中项平滑定位到可见位置
  useEffect(() => {
    if (!open) return;
    const scrollToIdx = (el: HTMLDivElement | null, idx: number) => {
      if (!el) return;
      const itemHeight = 28;
      el.scrollTop = Math.max(0, idx * itemHeight - itemHeight * 2);
    };
    scrollToIdx(hourListRef.current, Number(curH));
    scrollToIdx(minListRef.current, Number(curM));
    scrollToIdx(secListRef.current, Number(curS));
  }, [open, activeSide]);

  const updatePart = (part: "h" | "m" | "s", val: string) => {
    const nextH = part === "h" ? val : curH;
    const nextM = part === "m" ? val : curM;
    const nextS = part === "s" ? val : curS;
    const nextStr = `${nextH}:${nextM}:${nextS}`;
    if (activeSide === "start") {
      onChange(nextStr, endTime);
    } else {
      onChange(startTime, nextStr);
    }
  };

  const commitTyped = (side: "start" | "end") => {
    const raw = side === "start" ? draftStart : draftEnd;
    const normalized = normalizeTypedTime(raw, side === "end");
    if (normalized) {
      if (side === "start") {
        setDraftStart(normalized);
        onChange(normalized, endTime);
      } else {
        setDraftEnd(normalized);
        onChange(startTime, normalized);
      }
    } else {
      if (side === "start") setDraftStart(startTime);
      else setDraftEnd(endTime);
    }
  };

  const applyRecentHours = (hours: number) => {
    const now = new Date();
    const from = new Date(now.getTime() - hours * 3600 * 1000);
    // 若跨午夜则截断至当天 00:00:00
    const startStr =
      from.getDate() !== now.getDate() ? "00:00:00" : formatHHMMSS(from);
    const endStr = formatHHMMSS(now);
    onChange(startStr, endStr);
    setOpen(false);
  };

  const presets: Array<{ label: string; apply: () => void; active?: boolean }> = [
    {
      label: "全天",
      active: startTime === "00:00:00" && endTime === "23:59:59",
      apply: () => {
        onChange("00:00:00", "23:59:59");
        setOpen(false);
      },
    },
    {
      label: "近 1 小时",
      apply: () => applyRecentHours(1),
    },
    {
      label: "上午",
      active: startTime === "08:00:00" && endTime === "12:00:00",
      apply: () => {
        onChange("08:00:00", "12:00:00");
        setOpen(false);
      },
    },
    {
      label: "下午",
      active: startTime === "12:00:00" && endTime === "18:00:00",
      apply: () => {
        onChange("12:00:00", "18:00:00");
        setOpen(false);
      },
    },
    {
      label: "晚间",
      active: startTime === "18:00:00" && endTime === "23:59:59",
      apply: () => {
        onChange("18:00:00", "23:59:59");
        setOpen(false);
      },
    },
  ];

  return (
    <div ref={containerRef} className="relative inline-flex items-center">
      {/* 一体化时间段输入框：支持直接键盘输入，点击弹出精致时间面板 */}
      <div
        className={`inline-flex h-8 items-center gap-1 rounded-[6px] border px-2 font-mono text-xs tabular-nums transition-colors ${
          disabled
            ? "cursor-not-allowed border-[#e5e5e5] bg-[#f4f4f5] text-[#a1a1aa]"
            : open
              ? "border-[#111111] bg-white text-[#111111]"
              : "border-[#dfdfdf] bg-white text-[#111111] hover:border-[#b5b5b5]"
        }`}
      >
        <Clock className="h-3.5 w-3.5 shrink-0 text-[#8c8c8c]" />
        <input
          type="text"
          disabled={disabled}
          value={draftStart}
          onFocus={() => {
            setActiveSide("start");
            setOpen(true);
          }}
          onChange={(e) => setDraftStart(e.target.value)}
          onBlur={() => commitTyped("start")}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              commitTyped("start");
              setOpen(false);
            }
          }}
          aria-label="开始时间"
          className={`w-[60px] rounded-[4px] bg-transparent px-0.5 text-center leading-none outline-none ${
            open && activeSide === "start" ? "bg-[#f4f4f5] font-medium text-[#111111]" : ""
          } disabled:cursor-not-allowed`}
        />
        <span className="select-none text-[#a3a3a3]">–</span>
        <input
          type="text"
          disabled={disabled}
          value={draftEnd}
          onFocus={() => {
            setActiveSide("end");
            setOpen(true);
          }}
          onChange={(e) => setDraftEnd(e.target.value)}
          onBlur={() => commitTyped("end")}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              commitTyped("end");
              setOpen(false);
            }
          }}
          aria-label="结束时间"
          className={`w-[60px] rounded-[4px] bg-transparent px-0.5 text-center leading-none outline-none ${
            open && activeSide === "end" ? "bg-[#f4f4f5] font-medium text-[#111111]" : ""
          } disabled:cursor-not-allowed`}
        />
      </div>

      {/* 自定义精致时间选择器弹层 */}
      {open && !disabled && (
        <div className="absolute left-0 top-[calc(100%+6px)] z-50 w-[264px] overflow-hidden rounded-[10px] border border-[#e5e5e5] bg-white shadow-[0_12px_32px_rgba(0,0,0,0.12)]">
          {/* 快捷时段预设 */}
          <div className="border-b border-[#f0f0f0] bg-[#fafafa] px-2.5 py-2">
            <div className="flex flex-wrap gap-1">
              {presets.map((p) => (
                <button
                  key={p.label}
                  type="button"
                  onClick={p.apply}
                  className={`rounded-[5px] px-2 py-1 text-[11px] leading-none transition-colors ${
                    p.active
                      ? "bg-[#111111] font-medium text-white"
                      : "border border-[#e5e5e5] bg-white text-[#525252] hover:border-[#111111] hover:text-[#111111]"
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          {/* 开始 / 结束切换标签 */}
          <div className="grid grid-cols-2 gap-1 border-b border-[#f0f0f0] p-1.5">
            <button
              type="button"
              onClick={() => setActiveSide("start")}
              className={`flex flex-col items-center rounded-[6px] py-1.5 transition-colors ${
                activeSide === "start"
                  ? "bg-[#111111] text-white"
                  : "text-[#525252] hover:bg-[#f4f4f5]"
              }`}
            >
              <span
                className={`text-[10px] ${
                  activeSide === "start" ? "text-[#a3a3a3]" : "text-[#8c8c8c]"
                }`}
              >
                开始时间
              </span>
              <span className="mt-0.5 font-mono text-xs font-medium tabular-nums">
                {startTime}
              </span>
            </button>
            <button
              type="button"
              onClick={() => setActiveSide("end")}
              className={`flex flex-col items-center rounded-[6px] py-1.5 transition-colors ${
                activeSide === "end"
                  ? "bg-[#111111] text-white"
                  : "text-[#525252] hover:bg-[#f4f4f5]"
              }`}
            >
              <span
                className={`text-[10px] ${
                  activeSide === "end" ? "text-[#a3a3a3]" : "text-[#8c8c8c]"
                }`}
              >
                结束时间
              </span>
              <span className="mt-0.5 font-mono text-xs font-medium tabular-nums">
                {endTime}
              </span>
            </button>
          </div>

          {/* 时 / 分 / 秒三列网格选择器 */}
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
                  className="h-[168px] overflow-y-auto px-1.5 py-1 [scrollbar-width:thin]"
                >
                  {col.list.map((val) => {
                    const selected = val === col.current;
                    return (
                      <button
                        key={val}
                        type="button"
                        onClick={() => updatePart(col.part, val)}
                        className={`mb-0.5 flex h-7 w-full items-center justify-center rounded-[5px] font-mono text-xs tabular-nums transition-colors ${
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

          {/* 底部确认栏 */}
          <div className="flex items-center justify-between border-t border-[#f0f0f0] bg-[#fafafa] px-2.5 py-1.5">
            <button
              type="button"
              onClick={() => onChange("00:00:00", "23:59:59")}
              className="text-[11px] text-[#6b7280] transition-colors hover:text-[#111111]"
            >
              重置全天
            </button>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded-[5px] bg-[#111111] px-2.5 py-1 text-[11px] font-medium text-white transition-colors hover:bg-[#262626]"
            >
              确定
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
