/**
 * GlassCard — настоящее «Liquid Obsidian Glass» под Android/iOS:
 * многослойный диагональный LinearGradient (155deg), верхний 1px спекулярный блик
 * и мягкий неоновый ореол/кромка по акценту, работающий красиво на AMOLED Android.
 */

import { LinearGradient } from 'expo-linear-gradient';
import React, { memo } from 'react';
import { StyleProp, StyleSheet, View, ViewStyle } from 'react-native';
import { SakuraColors } from '../../constants/colors';

export type GlassAccent = 'pink' | 'cyan' | 'violet' | 'warn' | 'neutral' | 'none';

interface GlassCardProps {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  accent?: GlassAccent;
}

interface AccentRecipe {
  border: string;
  topSheen: [string, string, string];
  wash: [string, string, string] | null;
}

const ACCENT_RECIPES: Record<GlassAccent, AccentRecipe> = {
  pink: {
    border: 'rgba(255, 100, 164, 0.34)',
    topSheen: ['rgba(255, 100, 164, 0.0)', 'rgba(255, 165, 208, 0.42)', 'rgba(255, 100, 164, 0.0)'],
    wash: ['rgba(255, 100, 164, 0.13)', 'rgba(197, 132, 255, 0.04)', 'rgba(10, 7, 17, 0.0)'],
  },
  cyan: {
    border: 'rgba(114, 239, 255, 0.32)',
    topSheen: ['rgba(114, 239, 255, 0.0)', 'rgba(165, 245, 255, 0.42)', 'rgba(114, 239, 255, 0.0)'],
    wash: ['rgba(114, 239, 255, 0.12)', 'rgba(197, 132, 255, 0.03)', 'rgba(10, 7, 17, 0.0)'],
  },
  violet: {
    border: 'rgba(197, 132, 255, 0.34)',
    topSheen: ['rgba(197, 132, 255, 0.0)', 'rgba(220, 182, 255, 0.42)', 'rgba(197, 132, 255, 0.0)'],
    wash: ['rgba(197, 132, 255, 0.13)', 'rgba(255, 100, 164, 0.04)', 'rgba(10, 7, 17, 0.0)'],
  },
  warn: {
    border: 'rgba(255, 184, 77, 0.38)',
    topSheen: ['rgba(255, 184, 77, 0.0)', 'rgba(255, 210, 130, 0.38)', 'rgba(255, 184, 77, 0.0)'],
    wash: ['rgba(255, 184, 77, 0.10)', 'rgba(255, 92, 122, 0.03)', 'rgba(10, 7, 17, 0.0)'],
  },
  neutral: {
    border: SakuraColors.line,
    topSheen: ['rgba(255, 255, 255, 0.0)', 'rgba(255, 244, 250, 0.16)', 'rgba(255, 255, 255, 0.0)'],
    wash: null,
  },
  none: {
    border: SakuraColors.line,
    topSheen: ['rgba(255, 255, 255, 0.0)', 'rgba(255, 244, 250, 0.16)', 'rgba(255, 255, 255, 0.0)'],
    wash: null,
  },
};

const GlassCardBase: React.FC<GlassCardProps> = ({ children, style, accent = 'none' }) => {
  const recipe = ACCENT_RECIPES[accent] ?? ACCENT_RECIPES.none;

  return (
    <View style={[styles.outer, { borderColor: recipe.border }, style]}>
      <LinearGradient
        pointerEvents="none"
        colors={['rgba(28, 20, 44, 0.80)', 'rgba(16, 12, 26, 0.86)', 'rgba(10, 7, 18, 0.92)']}
        locations={[0, 0.55, 1]}
        start={{ x: 0.08, y: 0 }}
        end={{ x: 0.92, y: 1 }}
        style={StyleSheet.absoluteFill}
      />
      {recipe.wash ? (
        <LinearGradient
          pointerEvents="none"
          colors={recipe.wash}
          locations={[0, 0.45, 1]}
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 1 }}
          style={StyleSheet.absoluteFill}
        />
      ) : null}
      <LinearGradient
        pointerEvents="none"
        colors={recipe.topSheen}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 0 }}
        style={styles.specularLine}
      />
      {children}
    </View>
  );
};

export const GlassCard = memo(GlassCardBase);

const styles = StyleSheet.create({
  outer: {
    borderRadius: 22,
    padding: 16,
    borderWidth: 1,
    overflow: 'hidden',
    backgroundColor: 'rgba(14, 10, 24, 0.65)',
  },
  specularLine: {
    position: 'absolute',
    top: 0,
    left: 14,
    right: 14,
    height: 1,
  },
});
