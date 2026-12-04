/**
 * MessageBubble — стеклянные бабблы 1-в-1 с Desktop Sakura v1.0.0 («Liquid Obsidian & Neural Sakura»):
 * у Сакуры — тёмное градиентное стекло с тонкой левой неоновой полоской #FF64A4;
 * у Мастера — глубокий сакурово-фиолетовый градиент со спекулярной кромкой.
 */

import { LinearGradient } from 'expo-linear-gradient';
import { CheckCheck, Clock3, Mic, Volume2, Zap } from 'lucide-react-native';
import React, { memo } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';
import { Message } from '../../api/types';
import { SakuraColors } from '../../constants/colors';
import { SakuraFonts, TABULAR_NUMS } from '../../constants/fonts';
import { SakuraLogo } from '../core/SakuraLogo';

interface MessageBubbleProps {
  message: Message;
}

function sourceLabel(m: Message): string {
  if (m.role === 'system') return 'система';
  if (m.channel === 'telegram') return 'Telegram';
  if (m.channel === 'proactive' || m.kind === 'proactive') return 'проактивно';
  if (m.device && m.device !== 'phone' && m.device !== 'telegram') return m.device.toUpperCase();
  if (m.channel === 'voice' || m.source === 'mic') return 'микрофон';
  return '';
}

const MessageBubbleBase: React.FC<MessageBubbleProps> = ({ message }) => {
  const isUser = message.role === 'user';
  const isSystem = message.role === 'system';
  const label = sourceLabel(message);

  const timeString = message.ts
    ? new Date(message.ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : '';

  if (isSystem && (message.kind === 'command' || message.kind === 'error')) {
    return (
      <View style={styles.actionLine}>
        <Zap
          size={12}
          color={message.kind === 'error' ? SakuraColors.error : SakuraColors.inkDim}
        />
        <Text
          style={[
            styles.actionText,
            message.kind === 'error' && { color: SakuraColors.error },
          ]}
          numberOfLines={2}>
          {message.text}
        </Text>
        <Text style={[styles.metaText, TABULAR_NUMS]}>{timeString}</Text>
      </View>
    );
  }

  if (isSystem) {
    return (
      <View style={styles.systemContainer}>
        <View style={styles.systemPill}>
          <Text style={[styles.systemText, TABULAR_NUMS]}>
            {message.text} · {timeString}
          </Text>
        </View>
      </View>
    );
  }

  if (isUser) {
    return (
      <Animated.View entering={FadeInDown.duration(180).springify()} style={styles.userRow}>
        <View style={styles.userBubble}>
          <LinearGradient
            pointerEvents="none"
            colors={['rgba(78, 30, 108, 0.86)', 'rgba(46, 20, 68, 0.90)', 'rgba(26, 15, 42, 0.94)']}
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 1 }}
            style={StyleSheet.absoluteFill}
          />
          <LinearGradient
            pointerEvents="none"
            colors={['rgba(255,100,164,0)', 'rgba(255,180,220,0.34)', 'rgba(197,132,255,0)']}
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 0 }}
            style={styles.topSpecular}
          />
          <Text style={styles.messageText}>{message.text}</Text>
          <View style={styles.metaRow}>
            {label ? (
              <View style={styles.sourceInline}>
                <Mic size={10} color={SakuraColors.cyan} />
                <Text style={[styles.metaText, { color: SakuraColors.cyan }]}>{label} ·</Text>
              </View>
            ) : null}
            <Text style={[styles.metaText, TABULAR_NUMS]}>{timeString}</Text>
            {message.pending ? (
              <Clock3 size={12} color={SakuraColors.inkDim} />
            ) : (
              <CheckCheck size={13} color={SakuraColors.accent} />
            )}
          </View>
        </View>
      </Animated.View>
    );
  }

  return (
    <Animated.View entering={FadeInDown.duration(200).springify()} style={styles.assistantRow}>
      <View style={styles.avatarWrap}>
        <SakuraLogo size={24} />
      </View>
      <View style={styles.assistantBubble}>
        <LinearGradient
          pointerEvents="none"
          colors={['rgba(28, 19, 44, 0.86)', 'rgba(16, 12, 26, 0.92)', 'rgba(10, 7, 17, 0.96)']}
          start={{ x: 0.05, y: 0 }}
          end={{ x: 0.95, y: 1 }}
          style={StyleSheet.absoluteFill}
        />
        <LinearGradient
          pointerEvents="none"
          colors={['rgba(255,100,164,0.08)', 'rgba(197,132,255,0.02)', 'rgba(0,0,0,0)']}
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 1 }}
          style={StyleSheet.absoluteFill}
        />
        <LinearGradient
          pointerEvents="none"
          colors={['rgba(255,100,164,0.35)', 'rgba(255,244,250,0.16)', 'rgba(255,255,255,0)']}
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 0 }}
          style={styles.topSpecular}
        />
        <View style={styles.assistantLeftBar} />

        <View style={styles.assistantHeader}>
          <Text style={styles.authorTitle}>Sakura</Text>
          {message.streaming && (
            <View style={styles.chipAccent}>
              <Text style={styles.chipAccentText}>печатает…</Text>
            </View>
          )}
          {message.kind === 'proactive' && (
            <View style={styles.chipAccent}>
              <Text style={styles.chipAccentText}>проактивно</Text>
            </View>
          )}
        </View>
        {message.kind === 'voice_only' ? (
          <View style={styles.voiceOnlyRow}>
            <Volume2 size={14} color={SakuraColors.inkDim} />
            <Text style={styles.voiceOnlyText}>{message.text}</Text>
          </View>
        ) : (
          <Text style={styles.messageText}>
            {message.text}
            {message.streaming ? ' ▍' : ''}
          </Text>
        )}
        <View style={styles.metaRow}>
          {label ? <Text style={styles.metaText}>{label} ·</Text> : null}
          <Text style={[styles.metaText, TABULAR_NUMS]}>{timeString}</Text>
        </View>
      </View>
    </Animated.View>
  );
};

export const MessageBubble = memo(MessageBubbleBase);

const styles = StyleSheet.create({
  userRow: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    paddingHorizontal: 14,
    marginVertical: 4,
  },
  userBubble: {
    position: 'relative',
    maxWidth: '84%',
    borderRadius: 20,
    borderBottomRightRadius: 6,
    paddingHorizontal: 14,
    paddingVertical: 11,
    borderWidth: 1,
    borderColor: 'rgba(255, 100, 164, 0.28)',
    overflow: 'hidden',
  },
  assistantRow: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 8,
    paddingHorizontal: 14,
    marginVertical: 4,
  },
  avatarWrap: {
    marginBottom: 4,
  },
  assistantBubble: {
    position: 'relative',
    maxWidth: '82%',
    borderRadius: 20,
    borderBottomLeftRadius: 6,
    paddingLeft: 16,
    paddingRight: 14,
    paddingVertical: 11,
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.085)',
    overflow: 'hidden',
  },
  assistantLeftBar: {
    position: 'absolute',
    left: 0,
    top: 14,
    bottom: 14,
    width: 2.5,
    borderRadius: 2,
    backgroundColor: SakuraColors.accent,
  },
  topSpecular: {
    position: 'absolute',
    top: 0,
    left: 12,
    right: 12,
    height: 1,
  },
  assistantHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    marginBottom: 3,
  },
  authorTitle: {
    fontFamily: SakuraFonts.sansBold,
    fontSize: 12,
    color: SakuraColors.accent,
  },
  chipAccent: {
    backgroundColor: SakuraColors.accentSoft,
    paddingHorizontal: 6,
    paddingVertical: 1,
    borderRadius: 999,
  },
  chipAccentText: {
    fontFamily: SakuraFonts.sansSemi,
    fontSize: 10,
    color: SakuraColors.accentLight,
  },
  messageText: {
    fontFamily: SakuraFonts.sans,
    fontSize: 14.5,
    lineHeight: 20.5,
    color: SakuraColors.ink,
  },
  voiceOnlyRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  voiceOnlyText: {
    fontFamily: SakuraFonts.sans,
    fontSize: 14,
    fontStyle: 'italic',
    color: SakuraColors.inkDim,
  },
  metaRow: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    alignItems: 'center',
    gap: 5,
    marginTop: 5,
  },
  sourceInline: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
  },
  metaText: {
    fontFamily: SakuraFonts.sansMedium,
    fontSize: 10.5,
    color: SakuraColors.inkDim,
  },
  systemContainer: {
    alignItems: 'center',
    marginVertical: 6,
    paddingHorizontal: 20,
  },
  systemPill: {
    backgroundColor: 'rgba(255, 255, 255, 0.045)',
    borderWidth: 1,
    borderColor: SakuraColors.line,
    paddingHorizontal: 12,
    paddingVertical: 4,
    borderRadius: 999,
  },
  systemText: {
    fontFamily: SakuraFonts.sans,
    fontSize: 11,
    color: SakuraColors.inkDim,
    textAlign: 'center',
  },
  actionLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingLeft: 44,
    paddingRight: 16,
    marginVertical: 3,
  },
  actionText: {
    fontFamily: SakuraFonts.sans,
    flex: 1,
    fontSize: 12,
    color: SakuraColors.inkDim,
  },
});
