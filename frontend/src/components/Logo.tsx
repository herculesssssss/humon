import React from "react";

interface LogoProps {
  size?: number;
}

/**
 * Humon 极简几何标志：深炭基底 + 双柱哨兵字形 + 翡翠绿实时信号点。
 */
export const HumonLogo: React.FC<LogoProps> = ({ size = 28 }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 32 32"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    aria-label="Humon"
    className="shrink-0"
  >
    <rect width="32" height="32" rx="7" fill="#171717" />
    {/* 左侧哨兵立柱 */}
    <rect x="7.5" y="8" width="4" height="16" rx="1.25" fill="#ffffff" />
    {/* 横向连桥 */}
    <rect x="11.5" y="14.25" width="9" height="3.2" fill="#ffffff" fillOpacity="0.9" />
    {/* 右侧立柱下半 */}
    <rect x="20.5" y="14.25" width="4" height="9.75" rx="1.25" fill="#ffffff" />
    {/* 翡翠绿高警觉信号节点 */}
    <rect x="20.5" y="8" width="4" height="4.25" rx="1.25" fill="#3ecf8e" />
  </svg>
);
