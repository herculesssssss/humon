import React from "react";

interface LogoProps {
  size?: number;
}

/**
 * Humon 狐獴哨兵极简几何徽标：警觉昂首剪影 + 冰蓝监控信号弧。
 */
export const HumonLogo: React.FC<LogoProps> = ({ size = 28 }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 36 36"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    aria-label="Humon"
  >
    <rect width="36" height="36" rx="8" fill="#121721" stroke="#232C3D" strokeWidth="1.5" />
    {/* 狐獴抬头站岗剪影 */}
    <path
      d="M12.5 29C12.5 24.2 13.8 19.6 15.2 16.2C15.9 14.5 15.3 12.7 16.2 11.2C17.2 9.6 19.3 9.2 21.1 10.1C22.4 10.7 23.2 11.8 23.8 12.6L25.5 13.2C26.1 13.4 26.1 14.3 25.4 14.5L22.5 15.2C21.8 16.8 21.3 18.8 21.6 21.5C21.9 24.3 22.8 26.8 23.4 29H12.5Z"
      fill="#E6EDF3"
    />
    {/* 狐獴标志性深色眼斑与警觉目光 */}
    <circle cx="20.4" cy="12.5" r="1.35" fill="#0B0E14" />
    {/* 哨兵雷达信号弧 */}
    <path
      d="M24.8 7.5C26.9 8.2 28.4 10 28.9 12.1"
      stroke="#38BDF8"
      strokeWidth="1.8"
      strokeLinecap="round"
    />
    <path
      d="M26.4 5.2C29.4 6.2 31.4 8.8 32 11.8"
      stroke="#38BDF8"
      strokeOpacity="0.45"
      strokeWidth="1.6"
      strokeLinecap="round"
    />
  </svg>
);
