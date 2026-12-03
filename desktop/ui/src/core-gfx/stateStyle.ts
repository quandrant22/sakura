// Палитра состояний «Liquid Obsidian & Neural Sakura» (design/sakura-neural-core.tokens.json):
// используется 3D-орбом, левой колонкой, плавающим ПК-Орбом, динамическим фоном App и сценой.
import type { CoreVisualState } from "./coreFrame";

export interface StateStyle {
  /** Основной неоновый цвет состояния (индикатор, кромка, акцент). */
  color: string;
  /** Глубокий вторичный цвет градиента. */
  deep: string;
  /** Свечение вокруг (rgba). */
  glow: string;
  /** Живое ambient-свечение фона окна (первый и второй радиальный градиенты). */
  ambientA: string;
  ambientB: string;
  /** Катакана состояния. */
  kana: string;
  /** Краткий статус. */
  label: string;
  /** Развёрнутый статус для плавающего HUD. */
  hudStatus: string;
}

export const STATE_STYLE: Record<CoreVisualState, StateStyle> = {
  idle: {
    color: "#FF64A4",
    deep: "#3E0074",
    glow: "rgba(255, 100, 164, 0.42)",
    ambientA: "rgba(255, 100, 164, 0.14)",
    ambientB: "rgba(197, 132, 255, 0.11)",
    kana: "待機中",
    label: "Онлайн",
    hudStatus: "Рядом · готова помочь",
  },
  listening: {
    color: "#FF5CB8",
    deep: "#1B2A8F",
    glow: "rgba(255, 92, 184, 0.55)",
    ambientA: "rgba(255, 76, 175, 0.22)",
    ambientB: "rgba(114, 239, 255, 0.16)",
    kana: "聴取中",
    label: "Слушаю",
    hudStatus: "Слушаю…",
  },
  thinking: {
    color: "#72EFFF",
    deep: "#5B26A8",
    glow: "rgba(114, 239, 255, 0.50)",
    ambientA: "rgba(114, 239, 255, 0.20)",
    ambientB: "rgba(197, 132, 255, 0.18)",
    kana: "思考中",
    label: "Думаю",
    hudStatus: "Думаю / ищу…",
  },
  speaking: {
    color: "#FF85B8",
    deep: "#6D1B9E",
    glow: "rgba(255, 133, 184, 0.58)",
    ambientA: "rgba(255, 133, 184, 0.22)",
    ambientB: "rgba(197, 132, 255, 0.18)",
    kana: "発話中",
    label: "Говорю",
    hudStatus: "Говорю…",
  },
  offline: {
    color: "#7A6E88",
    deep: "#1D1628",
    glow: "rgba(122, 110, 136, 0.22)",
    ambientA: "rgba(100, 82, 128, 0.08)",
    ambientB: "rgba(60, 50, 80, 0.06)",
    kana: "切断",
    label: "Нет связи",
    hudStatus: "Нет связи",
  },
};
