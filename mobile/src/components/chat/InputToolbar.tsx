/**
 * InputToolbar — парящая стеклянная капсула ввода в стиле Liquid Obsidian & Neural Sakura
 * с быстрыми подсказками, PTT и тактильным откликом Haptics.
 */

import * as Haptics from 'expo-haptics';
import { LinearGradient } from 'expo-linear-gradient';
import { Mic, Send } from 'lucide-react-native';
import React, { useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SakuraColors } from '../../constants/colors';
import { SakuraFonts } from '../../constants/fonts';
import { ACCENT_THEMES, usePhoneSettingsStore } from '../../stores/usePhoneSettingsStore';

const QUICK_PROMPTS = ['Что у меня сегодня?', 'Погода', 'Включи музыку', 'Статус ПК'];

interface InputToolbarProps {
  onSendText: (text: string) => void;
  onVoiceStart: () => void;
  onVoiceEnd: () => void;
  isSending?: boolean;
  showPrompts?: boolean;
}

export const InputToolbar: React.FC<InputToolbarProps> = ({
  onSendText,
  onVoiceStart,
  onVoiceEnd,
  isSending = false,
  showPrompts = true,
}) => {
  const [text, setText] = useState('');
  const [isRecording, setIsRecording] = useState(false);
  const [isFocused, setIsFocused] = useState(false);

  const accentId = usePhoneSettingsStore((s) => s.accentTheme);
  const hapticsEnabled = usePhoneSettingsStore((s) => s.hapticsEnabled);
  const accent = ACCENT_THEMES[accentId].accent;

  const haptic = (style = Haptics.ImpactFeedbackStyle.Light) => {
    if (!hapticsEnabled) return;
    try {
      void Haptics.impactAsync(style);
    } catch {}
  };

  const handleSend = (overrideText?: string) => {
    const val = (overrideText ?? text).trim();
    if (!val || isSending) return;
    haptic(Haptics.ImpactFeedbackStyle.Light);
    onSendText(val);
    if (!overrideText) setText('');
  };

  const handlePressIn = () => {
    haptic(Haptics.ImpactFeedbackStyle.Medium);
    setIsRecording(true);
    onVoiceStart();
  };

  const handlePressOut = () => {
    if (isRecording) {
      if (hapticsEnabled) {
        try {
          void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        } catch {}
      }
      setIsRecording(false);
      onVoiceEnd();
    }
  };

  const hasText = text.trim().length > 0;

  return (
    <View style={styles.wrapper}>
      {showPrompts && !isFocused && (
        <ScrollView
          horizontal
          keyboardShouldPersistTaps="handled"
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.promptsRow}>
          {QUICK_PROMPTS.map((prompt) => (
            <Pressable
              key={prompt}
              style={({ pressed }) => [styles.promptChip, pressed && { opacity: 0.75 }]}
              onPress={() => handleSend(prompt)}>
              <Text style={styles.promptText}>{prompt}</Text>
            </Pressable>
          ))}
        </ScrollView>
      )}

      <View
        style={[
          styles.bar,
          isFocused && { borderColor: accent + '88' },
          isRecording && { borderColor: SakuraColors.cyan + 'BB' },
        ]}>
        <LinearGradient
          pointerEvents="none"
          colors={
            isRecording
              ? ['rgba(20, 30, 48, 0.94)', 'rgba(13, 18, 32, 0.96)']
              : ['rgba(26, 19, 41, 0.92)', 'rgba(14, 10, 24, 0.96)']
          }
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 1 }}
          style={StyleSheet.absoluteFill}
        />
        <LinearGradient
          pointerEvents="none"
          colors={['rgba(255,255,255,0)', 'rgba(255,244,250,0.16)', 'rgba(255,255,255,0)']}
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 0 }}
          style={styles.topSpecular}
        />

        <Pressable
          style={({ pressed }) => [
            styles.micButton,
            isRecording && styles.micRecording,
            pressed && styles.pressed,
          ]}
          onPressIn={handlePressIn}
          onPressOut={handlePressOut}>
          <Mic size={18} color={isRecording ? '#07050C' : SakuraColors.cyan} />
        </Pressable>

        <TextInput
          style={styles.input}
          placeholder={isRecording ? 'Говорите…' : 'Написать Сакуре…'}
          placeholderTextColor={isRecording ? SakuraColors.cyan : 'rgba(255, 244, 250, 0.42)'}
          selectionColor={accent}
          cursorColor={accent}
          value={text}
          onChangeText={setText}
          onFocus={() => setIsFocused(true)}
          onBlur={() => setIsFocused(false)}
          multiline
          maxLength={4000}
          textAlignVertical="center"
          blurOnSubmit={false}
          editable={!isRecording}
          underlineColorAndroid="transparent"
        />

        <Pressable
          style={({ pressed }) => [
            styles.sendButton,
            hasText ? { backgroundColor: accent } : styles.sendButtonDisabled,
            pressed && hasText ? styles.pressed : null,
          ]}
          onPress={() => handleSend()}
          disabled={!hasText || isSending}>
          <Send size={16} color={hasText ? '#FFF4FA' : SakuraColors.textMuted} />
        </Pressable>
      </View>
    </View>
  );
};

const styles = StyleSheet.create({
  wrapper: {
    backgroundColor: 'transparent',
    paddingTop: 4,
    paddingBottom: 8,
  },
  promptsRow: {
    paddingHorizontal: 14,
    paddingBottom: 8,
    gap: 8,
  },
  promptChip: {
    backgroundColor: 'rgba(24, 17, 38, 0.86)',
    borderWidth: 1,
    borderColor: SakuraColors.lineStrong,
    borderRadius: 999,
    paddingHorizontal: 13,
    paddingVertical: 6.5,
  },
  promptText: {
    fontFamily: SakuraFonts.sansSemi,
    color: SakuraColors.ink,
    fontSize: 12,
  },
  bar: {
    position: 'relative',
    flexDirection: 'row',
    alignItems: 'flex-end',
    marginHorizontal: 12,
    paddingHorizontal: 6,
    paddingVertical: 6,
    borderRadius: 26,
    borderWidth: 1.2,
    borderColor: SakuraColors.lineStrong,
    overflow: 'hidden',
    gap: 8,
  },
  topSpecular: {
    position: 'absolute',
    top: 0,
    left: 18,
    right: 18,
    height: 1,
  },
  micButton: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: SakuraColors.cyanMuted,
    borderWidth: 1,
    borderColor: 'rgba(114, 239, 255, 0.25)',
    justifyContent: 'center',
    alignItems: 'center',
  },
  micRecording: {
    backgroundColor: SakuraColors.cyan,
    borderColor: SakuraColors.cyan,
    transform: [{ scale: 1.06 }],
  },
  input: {
    fontFamily: SakuraFonts.sans,
    flex: 1,
    minHeight: 40,
    maxHeight: 116,
    color: SakuraColors.ink,
    fontSize: 15,
    lineHeight: 20,
    paddingHorizontal: 6,
    paddingTop: 9,
    paddingBottom: 9,
  },
  sendButton: {
    width: 40,
    height: 40,
    borderRadius: 20,
    justifyContent: 'center',
    alignItems: 'center',
  },
  sendButtonDisabled: {
    backgroundColor: 'rgba(255, 255, 255, 0.06)',
  },
  pressed: {
    opacity: 0.82,
  },
});
