import React, { useId } from "react";

interface LogoProps {
  size?: number;
}

/**
 * Humon 极简几何标志：深炭基底 + 一体闭合无缝字形 + 翡翠绿实时信号点。
 */
export const HumonLogo: React.FC<LogoProps> = ({ size = 28 }) => {
  const uid = useId().replace(/:/g, "");
  const bgId = `humon-bg-${uid}`;
  const rimId = `humon-rim-${uid}`;
  const glyphId = `humon-glyph-${uid}`;
  const signalId = `humon-signal-${uid}`;

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 128 128"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-label="Humon"
      className="shrink-0"
    >
      <defs>
        <linearGradient id={bgId} x1="64" y1="2" x2="64" y2="126" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#242629" />
          <stop offset="55%" stopColor="#17181a" />
          <stop offset="100%" stopColor="#0f1012" />
        </linearGradient>
        <linearGradient id={rimId} x1="64" y1="2" x2="64" y2="126" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#ffffff" stopOpacity="0.24" />
          <stop offset="40%" stopColor="#ffffff" stopOpacity="0.08" />
          <stop offset="100%" stopColor="#ffffff" stopOpacity="0.04" />
        </linearGradient>
        <linearGradient id={glyphId} x1="64" y1="30" x2="64" y2="98" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#ffffff" />
          <stop offset="100%" stopColor="#eef0f2" />
        </linearGradient>
        <linearGradient id={signalId} x1="89" y1="30" x2="89" y2="48" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#53e8a4" />
          <stop offset="100%" stopColor="#28bd7b" />
        </linearGradient>
      </defs>

      <rect x="2" y="2" width="124" height="124" rx="28" fill={`url(#${bgId})`} />
      <rect x="2.5" y="2.5" width="123" height="123" rx="27.5" stroke={`url(#${rimId})`} strokeWidth="1" />
      <path
        d="M35 30H43A5 5 0 0 1 48 35V56H93A5 5 0 0 1 98 61V93A5 5 0 0 1 93 98H85A5 5 0 0 1 80 93V72H48V93A5 5 0 0 1 43 98H35A5 5 0 0 1 30 93V35A5 5 0 0 1 35 30Z"
        fill={`url(#${glyphId})`}
      />
      <rect x="80" y="30" width="18" height="18" rx="5" fill={`url(#${signalId})`} />
    </svg>
  );
};
