/**
 * Типографика «Liquid Obsidian & Neural Sakura»:
 * - Orbitron — бренд SAKURA, латиница HUD, счётчики, таймеры (tabular-nums).
 * - Inter — кириллица и весь основной интерфейс.
 */

import type { TextStyle } from 'react-native';

export const SakuraFonts = {
  display: 'Orbitron_700Bold',
  displayMedium: 'Orbitron_500Medium',
  displaySemi: 'Orbitron_600SemiBold',
  displayExtra: 'Orbitron_800ExtraBold',

  sans: 'Inter_400Regular',
  sansMedium: 'Inter_500Medium',
  sansSemi: 'Inter_600SemiBold',
  sansBold: 'Inter_700Bold',
} as const;

export const TABULAR_NUMS: TextStyle = {
  fontVariant: ['tabular-nums'],
};
