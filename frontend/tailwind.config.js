/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          '"Inter"',
          "-apple-system",
          "BlinkMacSystemFont",
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei"',
          '"Noto Sans SC"',
          "system-ui",
          "sans-serif",
        ],
        mono: [
          '"JetBrains Mono"',
          '"SF Mono"',
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          '"Liberation Mono"',
          "monospace",
        ],
      },
      colors: {
        brand: {
          DEFAULT: "#3ecf8e",
          deep: "#24b47e",
          soft: "#4ade80",
        },
        canvas: {
          DEFAULT: "#ffffff",
          soft: "#fafafa",
          night: "#1c1c1c",
          "night-soft": "#202020",
        },
        hairline: {
          DEFAULT: "#dfdfdf",
          strong: "#c7c7c7",
          cool: "#ededed",
          "cool-2": "#efefef",
          "cool-3": "#d4d4d4",
        },
        ink: {
          DEFAULT: "#111111",
          secondary: "#262626",
          mute: "#525252",
          "mute-2": "#6b7280",
          faint: "#8c8c8c",
        },
      },
      boxShadow: {
        "level-1": "0 1px 3px rgba(0, 0, 0, 0.06)",
        "level-2": "0 8px 24px rgba(0, 0, 0, 0.08)",
        "level-3": "0 16px 48px rgba(0, 0, 0, 0.12)",
      },
    },
  },
  plugins: [],
};
