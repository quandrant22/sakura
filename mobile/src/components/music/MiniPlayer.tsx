/**
 * MiniPlayer — парящий стеклянный мини-плеер Яндекс.Музыки в стиле Liquid Obsidian Glass:
 * градиентное стекло, спекулярная кромка, живой эквалайзер и градиентный прогресс-бар.
 */

import * as Haptics from 'expo-haptics';
import { Image } from 'expo-image';
import { LinearGradient } from 'expo-linear-gradient';
import { useRouter } from 'expo-router';
import { Disc3, Heart, Pause, Play, SkipForward } from 'lucide-react-native';
import React, { memo } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SakuraColors } from '../../constants/colors';
import { SakuraFonts } from '../../constants/fonts';
import { useMusicProgressStore } from '../../stores/useMusicProgressStore';
import { useMusicStore } from '../../stores/useMusicStore';
import { ACCENT_THEMES, usePhoneSettingsStore } from '../../stores/usePhoneSettingsStore';
import { LiveEqualizer } from './LiveEqualizer';

function MiniProgressBarBase({
  accent,
  fallbackDurationMs,
}: {
  accent: string;
  fallbackDurationMs: number;
}) {
  const positionMs = useMusicProgressStore((s) => s.positionMs);
  const durationMs = useMusicProgressStore((s) => s.durationMs) || fallbackDurationMs;
  const progressPct =
    durationMs > 0 ? Math.min(100, Math.max(0, (positionMs / durationMs) * 100)) : 0;

  return (
    <View style={styles.progressTrack}>
      <LinearGradient
        colors={[accent, SakuraColors.purple, SakuraColors.cyan]}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 0 }}
        style={[styles.progressFill, { width: `${progressPct}%` }]}
      />
    </View>
  );
}
const MiniProgressBar = memo(MiniProgressBarBase);

function MiniPlayerBase() {
  const router = useRouter();
  const currentTrack = useMusicStore((s) => s.currentTrack);
  const isPlaying = useMusicStore((s) => s.isPlaying);
  const isOffline = useMusicStore((s) =>
    s.currentTrack ? Boolean(s.cachedMap[s.currentTrack.id]) : false
  );
  const togglePlayPause = useMusicStore((s) => s.togglePlayPause);
  const nextTrack = useMusicStore((s) => s.nextTrack);
  const toggleCurrentLike = useMusicStore((s) => s.toggleCurrentLike);
  const setFullPlayerOpen = useMusicStore((s) => s.setFullPlayerOpen);
  const accentId = usePhoneSettingsStore((s) => s.accentTheme);
  const hapticsEnabled = usePhoneSettingsStore((s) => s.hapticsEnabled);
  const accent = ACCENT_THEMES[accentId].accent;

  if (!currentTrack) return null;

  const tap = () => {
    if (!hapticsEnabled) return;
    try {
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    } catch {}
  };

  return (
    <Pressable
      style={({ pressed }) => [
        styles.wrapper,
        { borderColor: accent + '40' },
        pressed && { opacity: 0.92 },
      ]}
      onPress={() => {
        tap();
        router.push('/(tabs)/music' as any);
        setFullPlayerOpen(true);
      }}>
      <LinearGradient
        pointerEvents="none"
        colors={['rgba(30, 21, 47, 0.93)', 'rgba(15, 11, 25, 0.96)', 'rgba(10, 7, 17, 0.98)']}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 1 }}
        style={StyleSheet.absoluteFill}
      />
      <LinearGradient
        pointerEvents="none"
        colors={['rgba(255,255,255,0)', accent + '55', 'rgba(255,255,255,0)']}
        start={{ x: 0, y: 0 }}
        end={{ x: 1, y: 0 }}
        style={styles.topSpecular}
      />

      <View style={styles.row}>
        <View style={styles.coverBox}>
          {currentTrack.coverUrl ? (
            <Image
              source={{ uri: currentTrack.coverUrl }}
              style={styles.cover}
              contentFit="cover"
              cachePolicy="memory-disk"
              transition={120}
            />
          ) : (
            <View style={[styles.cover, styles.coverPlaceholder]}>
              <Disc3 size={18} color={accent} />
            </View>
          )}
          {isPlaying && (
            <View style={styles.eqOverlay}>
              <LiveEqualizer active={isPlaying} color="#FFF4FA" height={12} />
            </View>
          )}
        </View>

        <View style={styles.meta}>
          <Text style={styles.title} numberOfLines={1}>
            {currentTrack.title}
          </Text>
          <Text style={styles.artist} numberOfLines={1}>
            {currentTrack.artist}
            {isOffline ? ' · оффлайн' : ''}
          </Text>
        </View>

        <View style={styles.controls}>
          <Pressable
            hitSlop={8}
            style={styles.iconBtn}
            onPress={(e) => {
              e.stopPropagation();
              tap();
              void toggleCurrentLike();
            }}>
            <Heart
              size={17}
              color={currentTrack.liked ? accent : SakuraColors.inkDim}
              fill={currentTrack.liked ? accent : 'transparent'}
            />
          </Pressable>

          <Pressable
            hitSlop={8}
            style={[styles.playBtn, { borderColor: accent + '88' }]}
            onPress={(e) => {
              e.stopPropagation();
              tap();
              void togglePlayPause();
            }}>
            <LinearGradient
              colors={[accent, SakuraColors.accentDeep]}
              start={{ x: 0, y: 0 }}
              end={{ x: 1, y: 1 }}
              style={StyleSheet.absoluteFill}
            />
            {isPlaying ? (
              <Pause size={15} color="#FFF4FA" fill="#FFF4FA" />
            ) : (
              <Play size={15} color="#FFF4FA" fill="#FFF4FA" />
            )}
          </Pressable>

          <Pressable
            hitSlop={8}
            style={styles.iconBtn}
            onPress={(e) => {
              e.stopPropagation();
              tap();
              void nextTrack();
            }}>
            <SkipForward size={17} color={SakuraColors.ink} />
          </Pressable>
        </View>
      </View>

      <MiniProgressBar accent={accent} fallbackDurationMs={currentTrack.durationMs} />
    </Pressable>
  );
}

export const MiniPlayer = memo(MiniPlayerBase);

const styles = StyleSheet.create({
  wrapper: {
    position: 'relative',
    marginHorizontal: 10,
    marginBottom: 8,
    borderRadius: 18,
    borderWidth: 1,
    overflow: 'hidden',
  },
  topSpecular: {
    position: 'absolute',
    top: 0,
    left: 16,
    right: 16,
    height: 1,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 10,
    paddingVertical: 8,
    gap: 10,
  },
  coverBox: {
    position: 'relative',
    width: 38,
    height: 38,
    borderRadius: 10,
    overflow: 'hidden',
  },
  cover: {
    width: 38,
    height: 38,
    borderRadius: 10,
    backgroundColor: 'rgba(255,255,255,0.06)',
  },
  eqOverlay: {
    position: 'absolute',
    inset: 0,
    backgroundColor: 'rgba(7, 5, 12, 0.48)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  coverPlaceholder: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  meta: {
    flex: 1,
    gap: 1,
  },
  title: {
    fontFamily: SakuraFonts.sansBold,
    fontSize: 13,
    color: SakuraColors.ink,
  },
  artist: {
    fontFamily: SakuraFonts.sans,
    fontSize: 11,
    color: SakuraColors.inkDim,
  },
  controls: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  iconBtn: {
    width: 32,
    height: 32,
    borderRadius: 10,
    alignItems: 'center',
    justifyContent: 'center',
  },
  playBtn: {
    width: 34,
    height: 34,
    borderRadius: 17,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  progressTrack: {
    height: 2.5,
    backgroundColor: 'rgba(255,255,255,0.08)',
  },
  progressFill: {
    height: 2.5,
  },
});
