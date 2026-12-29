import React from "react";
import { useI18n } from "../i18n/I18nContext";

const STATUS_STYLES: Record<string, { dot: string; bg: string; text: string }> = {
  healthy: { dot: "bg-[#22C55E]", bg: "bg-[#22C55E]/10", text: "text-[#22C55E]" },
  resolved: { dot: "bg-[#22C55E]", bg: "bg-[#22C55E]/10", text: "text-[#22C55E]" },
  warning: { dot: "bg-[#F59E0B]", bg: "bg-[#F59E0B]/10", text: "text-[#F59E0B]" },
  pending: { dot: "bg-[#F59E0B]", bg: "bg-[#F59E0B]/10", text: "text-[#F59E0B]" },
  critical: { dot: "bg-[#EF4444]", bg: "bg-[#EF4444]/10", text: "text-[#EF4444]" },
  firing: { dot: "bg-[#EF4444]", bg: "bg-[#EF4444]/10", text: "text-[#EF4444]" },
  down: { dot: "bg-[#EF4444]", bg: "bg-[#EF4444]/15", text: "text-[#EF4444]" },
  acked: { dot: "bg-[#38BDF8]", bg: "bg-[#38BDF8]/10", text: "text-[#38BDF8]" },
  silenced: { dot: "bg-[#8B949E]", bg: "bg-[#8B949E]/15", text: "text-[#8B949E]" },
  info: { dot: "bg-[#38BDF8]", bg: "bg-[#38BDF8]/10", text: "text-[#38BDF8]" },
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const { t } = useI18n();
  const style = STATUS_STYLES[status] ?? STATUS_STYLES.info;
  const label = t(`status.${status}`);
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded px-2 py-0.5 text-xs font-medium ${style.bg} ${style.text}`}
    >
      <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${style.dot}`} />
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
    return <span className="text-xs text-[#64748B]">—</span>;
  }
  const pct = Math.max(0, Math.min(100, value));
  const barColor =
    pct >= crit ? "bg-[#EF4444]" : pct >= warn ? "bg-[#F59E0B]" : "bg-[#38BDF8]";
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-[#181F2C]">
        <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="w-11 text-right font-mono text-xs tabular-nums text-[#E6EDF3]">
        {pct.toFixed(1)}%
      </span>
    </div>
  );
};
