/**
 * Палитра «Liquid Obsidian & Neural Sakura»
 * 1-в-1 с design/sakura-neural-core.tokens.json и desktop/ui/src/core-gfx/stateStyle.ts (Sakura v1.0.0).
 */

import { SakuraState } from '../api/types';

export const SakuraColors = {
  // Основные фоны (Liquid Obsidian)
  obsidian: '#000000',
  bg: '#07050C',
  bgDeep: '#0B0814',
  bar: '#0B0814',
  panel: 'rgba(16, 12, 25, 0.80)',
  panelSolid: '#100C19',
  panel2: 'rgba(24, 18, 37, 0.88)',
  panel2Solid: '#181225',
  bgCard: 'rgba(16, 12, 25, 0.80)',
  bgCardHover: 'rgba(27, 19, 42, 0.90)',
  bgInput: 'rgba(15, 11, 25, 0.86)',

  // Границы и спекулярные блики стекла
  line: 'rgba(255, 255, 255, 0.075)',
  lineStrong: 'rgba(255, 255, 255, 0.13)',
  glassHighlight: 'rgba(255, 255, 255, 0.14)',
  glassSpecularTop: 'rgba(255, 255, 255, 0.12)',
  borderSubtle: 'rgba(255, 255, 255, 0.075)',
  borderAccent: 'rgba(255, 100, 164, 0.36)',
  borderFocus: 'rgba(114, 239, 255, 0.48)',
  borderViolet: 'rgba(197, 132, 255, 0.38)',

  // Акценты бренда (design/sakura-neural-core.tokens.json)
  accent: '#FF64A4',
  accentLight: '#FF85B8',
  accentDeep: '#6E1A9E',
  accentSoft: 'rgba(255, 100, 164, 0.18)',
  accentBubble: 'rgba(255, 100, 164, 0.11)',
  pink: '#FF64A4',
  pinkLight: '#FF85B8',
  pinkMuted: 'rgba(255, 100, 164, 0.18)',
  pinkGlow: 'rgba(255, 100, 164, 0.36)',

  // Состояния и неоновые акценты
  cyan: '#72EFFF',
  cyanMuted: 'rgba(114, 239, 255, 0.14)',
  purple: '#C584FF',
  purpleDeep: '#3E0074',
  purpleMuted: 'rgba(197, 132, 255, 0.18)',
  coral: '#FF5C7A',
  gold: '#FFB84D',

  // Статусы
  online: '#44E8A2',
  onlineSoft: 'rgba(68, 232, 162, 0.15)',
  warn: '#FFB84D',
  warnSoft: 'rgba(255, 184, 77, 0.15)',
  connecting: '#FFB84D',
  error: '#FF5C7A',
  errorSoft: 'rgba(255, 92, 122, 0.16)',
  offline: '#7A6E88',

  // Типографика (Pearl)
  ink: '#FFF4FA',
  inkDim: '#A294B3',
  textPrimary: '#FFF4FA',
  textSecondary: '#A294B3',
  textMuted: '#6D6180',
  textAccent: '#FF64A4',
} as const;

export interface CoreStateTheme {
  color: string;
  deep: string;
  glow: string;
  ambientA: string;
  ambientB: string;
  kana: string;
  label: string;
  hudStatus: string;
}

/** 1-в-1 с desktop/ui/src/core-gfx/stateStyle.ts */
export const CORE_STATE_STYLE: Record<SakuraState | 'offline', CoreStateTheme> = {
  idle: {
    color: '#FF64A4',
    deep: '#3E0074',
    glow: 'rgba(255, 100, 164, 0.42)',
    ambientA: 'rgba(255, 100, 164, 0.16)',
    ambientB: 'rgba(197, 132, 255, 0.12)',
    kana: '待機中',
    label: 'Онлайн',
    hudStatus: 'Рядом · готова помочь',
  },
  listening: {
    color: '#FF5CB8',
    deep: '#1B2A8F',
    glow: 'rgba(255, 92, 184, 0.55)',
    ambientA: 'rgba(255, 76, 175, 0.24)',
    ambientB: 'rgba(114, 239, 255, 0.18)',
    kana: '聴取中',
    label: 'Слушаю',
    hudStatus: 'Слушаю…',
  },
  thinking: {
    color: '#72EFFF',
    deep: '#5B26A8',
    glow: 'rgba(114, 239, 255, 0.50)',
    ambientA: 'rgba(114, 239, 255, 0.22)',
    ambientB: 'rgba(197, 132, 255, 0.18)',
    kana: '思考中',
    label: 'Думаю',
    hudStatus: 'Думаю / ищу…',
  },
  speaking: {
    color: '#FF85B8',
    deep: '#6D1B9E',
    glow: 'rgba(255, 133, 184, 0.58)',
    ambientA: 'rgba(255, 133, 184, 0.24)',
    ambientB: 'rgba(197, 132, 255, 0.18)',
    kana: '発話中',
    label: 'Говорю',
    hudStatus: 'Говорю…',
  },
  offline: {
    color: '#7A6E88',
    deep: '#1D1628',
    glow: 'rgba(122, 110, 136, 0.22)',
    ambientA: 'rgba(100, 82, 128, 0.08)',
    ambientB: 'rgba(60, 50, 80, 0.06)',
    kana: '切断',
    label: 'Нет связи',
    hudStatus: 'Нет связи',
  },
};
