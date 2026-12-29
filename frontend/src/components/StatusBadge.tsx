import React from "react";
import { useI18n } from "../i18n/I18nContext";

interface StatusStyle {
  dot: string;
  bg: string;
  border: string;
  text: string;
  pulse?: boolean;
}

const STATUS_STYLES: Record<string, StatusStyle> = {
  healthy: {
    dot: "bg-[#22c55e]",
    bg: "bg-[#f0fdf4]",
    border: "border-[#bbf7d0]",
    text: "text-[#166534]",
  },
  resolved: {
    dot: "bg-[#22c55e]",
    bg: "bg-[#f0fdf4]",
    border: "border-[#bbf7d0]",
    text: "text-[#166534]",
  },
  warning: {
    dot: "bg-[#f59e0b]",
    bg: "bg-[#fffbeb]",
    border: "border-[#fde68a]",
    text: "text-[#92400e]",
  },
  pending: {
    dot: "bg-[#f59e0b]",
    bg: "bg-[#fffbeb]",
    border: "border-[#fde68a]",
    text: "text-[#92400e]",
  },
  critical: {
    dot: "bg-[#ef4444]",
    bg: "bg-[#fef2f2]",
    border: "border-[#fecaca]",
    text: "text-[#b91c1c]",
  },
  firing: {
    dot: "bg-[#ef4444]",
    bg: "bg-[#fef2f2]",
    border: "border-[#fecaca]",
    text: "text-[#b91c1c]",
    pulse: true,
  },
  down: {
    dot: "bg-[#dc2626]",
    bg: "bg-[#fef2f2]",
    border: "border-[#fca5a5]",
    text: "text-[#991b1b]",
  },
  acked: {
    dot: "bg-[#2563eb]",
    bg: "bg-[#eff6ff]",
    border: "border-[#bfdbfe]",
    text: "text-[#1e40af]",
  },
  silenced: {
    dot: "bg-[#737373]",
    bg: "bg-[#f5f5f5]",
    border: "border-[#e5e5e5]",
    text: "text-[#525252]",
  },
  info: {
    dot: "bg-[#525252]",
    bg: "bg-[#f5f5f5]",
    border: "border-[#dfdfdf]",
    text: "text-[#262626]",
  },
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const { t } = useI18n();
  const style = STATUS_STYLES[status] ?? STATUS_STYLES.info;
  const label = t(`status.${status}`);
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-medium leading-4 ${style.bg} ${style.border} ${style.text}`}
    >
      <span className="relative flex h-1.5 w-1.5 shrink-0">
        {style.pulse && (
          <span
            className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 ${style.dot}`}
          />
        )}
        <span className={`relative inline-flex h-1.5 w-1.5 rounded-full ${style.dot}`} />
      </span>
      {label === `status.${status}` ? status : label}
    </span>
  );
};

export const MiniBar: React.FC<{ value?: number; warn?: number; crit?: number }> = ({
  value,
  warn = 70,
  crit = 85,
}) => {
  if (value === undefined || Number.isNaN(value)) {
    return <span className="text-[13px] text-[#8c8c8c]">—</span>;
  }
  const pct = Math.max(0, Math.min(100, value));
  const barColor =
    pct >= crit ? "bg-[#ef4444]" : pct >= warn ? "bg-[#f59e0b]" : "bg-[#24b47e]";
  const textColor =
    pct >= crit ? "text-[#b91c1c]" : pct >= warn ? "text-[#92400e]" : "text-[#111111]";

  return (
    <div className="flex items-center gap-2 whitespace-nowrap">
      <div className="h-1.5 w-12 overflow-hidden rounded-full bg-[#e5e5e5]">
        <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
      </div>
      <span className={`w-11 text-right text-[13px] font-medium tabular-nums ${textColor}`}>
        {pct.toFixed(1)}%
      </span>
    </div>
  );
};
