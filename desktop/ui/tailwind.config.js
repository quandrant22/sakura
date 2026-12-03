/** Цвета — токены дизайн-системы «Liquid Obsidian & Neural Sakura» (design/sakura-neural-core.tokens.json).
 *  Значения каналов RGB в src/index.css (:root — «Liquid Obsidian», [data-theme="sketch"] — «Как в наброске»). */
const c = (v) => `rgb(var(--${v}) / <alpha-value>)`;

/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./preview-core.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: c("bg"),
        bar: c("bar"),
        panel: c("panel"),
        panel2: c("panel2"),
        line: "var(--line)",
        accent: {
          DEFAULT: c("accent"),
          light: c("accent-light"),
          deep: c("accent-deep"),
          soft: "var(--accent-soft)",
        },
        cyan: { neural: c("cyan") },
        purple: { neural: c("purple") },
        coral: { alert: c("coral") },
        ink: { DEFAULT: c("ink"), dim: c("ink-dim") },
        online: c("online"),
        warn: c("warn"),
        ym: { yellow: c("ym-yellow"), on: c("ym-on-yellow"), bar: c("ym-bar") },
      },
      backgroundImage: {
        "accent-grad": "linear-gradient(135deg, rgb(var(--accent)), rgb(var(--accent-deep)))",
        "neural-grad": "linear-gradient(135deg, rgb(var(--accent)) 0%, rgb(var(--purple)) 55%, rgb(var(--cyan)) 100%)",
      },
      borderRadius: { win: "14px", card: "20px", panel: "20px", btn: "12px" },
      spacing: { gap: "20px", edge: "28px" },
      fontFamily: {
        sans: ["Inter", "Segoe UI", "system-ui", "sans-serif"],
        display: ["Orbitron", "Inter", "sans-serif"],
      },
      letterSpacing: { logo: "0.32em" },
      boxShadow: {
        soft: "0 12px 36px rgba(0, 0, 0, 0.48)",
        glow: "0 0 22px var(--accent-soft)",
        card: "inset 0 1px 0 rgba(255, 255, 255, 0.09), 0 14px 40px rgba(0, 0, 0, 0.45)",
      },
      transitionDuration: { DEFAULT: "200ms" },
    },
  },
  plugins: [],
};
