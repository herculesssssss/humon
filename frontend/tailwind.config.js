/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"IBM Plex Sans"', '"PingFang SC"', '"Noto Sans SC"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', '"SF Mono"', "ui-monospace", "monospace"],
      },
      colors: {
        canvas: "#0B0E14",
        surface: "#121721",
        elevated: "#181F2C",
        line: "#232C3D",
        ink: {
          primary: "#E6EDF3",
          muted: "#8B949E",
          subtle: "#64748B",
        },
      },
    },
  },
  plugins: [],
};
