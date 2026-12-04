/**
 * Dedicated Chat Screen — кристально видимая строка ввода над клавиатурой (Android/iOS/Expo Go),
 * живой стриминг текста и единая лента сообщений.
 */

import * as Haptics from 'expo-haptics';
import { LinearGradient } from 'expo-linear-gradient';
import { useFocusEffect, useRouter } from 'expo-router';
import {
  KeyRound,
  MessageCircleHeart,
  RefreshCw,
  Volume2,
  VolumeX,
  WifiOff,
} from 'lucide-react-native';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  FlatList,
  Keyboard,
  KeyboardAvoidingView,
  LayoutChangeEvent,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { InputToolbar } from '../../components/chat/InputToolbar';
import { MessageBubble } from '../../components/chat/MessageBubble';
import { CORE_STATE_STYLE, SakuraColors } from '../../constants/colors';
import { SakuraFonts } from '../../constants/fonts';
import { useVoiceRecorder } from '../../hooks/useVoiceRecorder';
import { useChatStore } from '../../stores/useChatStore';
import { useConnectionStore } from '../../stores/useConnectionStore';
import { ACCENT_THEMES, usePhoneSettingsStore } from '../../stores/usePhoneSettingsStore';

export default function ChatScreen() {
  const router = useRouter();
  const linkState = useConnectionStore((s) => s.linkState);
  const linkInfo = useConnectionStore((s) => s.linkInfo);
  const messages = useChatStore((s) => s.messages);
  const sakuraState = useChatStore((s) => s.sakuraState);
  const isSending = useChatStore((s) => s.isSending);
  const isLoadingHistory = useChatStore((s) => s.isLoadingHistory);
  const bindEvents = useChatStore((s) => s.bindEvents);
  const loadHistory = useChatStore((s) => s.loadHistory);
  const sendMessage = useChatStore((s) => s.sendMessage);
  const accentTheme = usePhoneSettingsStore((s) => s.accentTheme);
  const voiceRepliesEnabled = usePhoneSettingsStore((s) => s.voiceRepliesEnabled);
  const hapticsEnabled = usePhoneSettingsStore((s) => s.hapticsEnabled);
  const showQuickPrompts = usePhoneSettingsStore((s) => s.showQuickPrompts);
  const updateSettings = usePhoneSettingsStore((s) => s.update);
  const { isRecording, micError, startRecording, stopAndSend } = useVoiceRecorder();

  const flatListRef = useRef<FlatList>(null);
  const baseHeightRef = useRef(0);
  const currentHeightRef = useRef(0);
  const kbVisibleRef = useRef(false);
  const scrollRafRef = useRef<number | null>(null);
  const [androidKbPad, setAndroidKbPad] = useState(0);

  const accent = ACCENT_THEMES[accentTheme].accent;
  const isConnected = linkState === 'connected';
  const needsPairing = linkState === 'pairing_required';
  const visualState = isConnected ? (isRecording ? 'listening' : sakuraState) : 'offline';
  const stateTheme = CORE_STATE_STYLE[visualState];

  useEffect(() => {
    bindEvents();
  }, [bindEvents]);

  useFocusEffect(
    useCallback(() => {
      if (isConnected) {
        void loadHistory();
      }
    }, [isConnected, loadHistory])
  );

  const lastMsg = messages[messages.length - 1];
  const lastMsgText = lastMsg?.text;
  const isStreamingLast = Boolean(lastMsg?.streaming);

  useEffect(() => {
    if (messages.length === 0) return;
    if (scrollRafRef.current !== null) {
      cancelAnimationFrame(scrollRafRef.current);
    }
    scrollRafRef.current = requestAnimationFrame(() => {
      scrollRafRef.current = null;
      flatListRef.current?.scrollToEnd({ animated: !isStreamingLast });
    });
    return () => {
      if (scrollRafRef.current !== null) {
        cancelAnimationFrame(scrollRafRef.current);
        scrollRafRef.current = null;
      }
    };
  }, [messages.length, lastMsgText, isStreamingLast]);

  useEffect(() => {
    if (Platform.OS !== 'android') return;
    const onShow = Keyboard.addListener('keyboardDidShow', (e) => {
      kbVisibleRef.current = true;
      const kbHeight = e?.endCoordinates?.height || 0;
      setTimeout(() => {
        const base = baseHeightRef.current;
        const cur = currentHeightRef.current;
        const resizedByOs = base > 0 && cur > 0 && base - cur > kbHeight * 0.4;
        setAndroidKbPad(resizedByOs ? 0 : kbHeight);
        flatListRef.current?.scrollToEnd({ animated: true });
      }, 45);
    });
    const onHide = Keyboard.addListener('keyboardDidHide', () => {
      kbVisibleRef.current = false;
      setAndroidKbPad(0);
    });
    return () => {
      onShow.remove();
      onHide.remove();
    };
  }, []);

  const handleLayout = (ev: LayoutChangeEvent) => {
    const h = ev.nativeEvent.layout.height;
    currentHeightRef.current = h;
    if (!kbVisibleRef.current && h > baseHeightRef.current) {
      baseHeightRef.current = h;
    }
  };

  const haptic = useCallback(() => {
    if (!hapticsEnabled) return;
    try {
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    } catch {}
  }, [hapticsEnabled]);

  const keyExtractor = useCallback((item: any) => item.id || String(item.ts), []);
  const renderMessageItem = useCallback(
    ({ item }: { item: any }) => <MessageBubble message={item} />,
    []
  );

  const chatBody = (
    <>
      {/* Шапка чата */}
      <View style={styles.topBar}>
        <View style={styles.titleChip}>
          <MessageCircleHeart size={16} color={accent} />
          <Text style={styles.titleText}>Диалог</Text>
          <View style={styles.dividerV} />
          <View
            style={[
              styles.dot,
              { backgroundColor: isConnected ? stateTheme.color : SakuraColors.warn },
            ]}
          />
          <Text style={styles.stateLabel}>
            {isRecording ? 'Слушаю…' : isConnected ? stateTheme.label : 'Оффлайн'}
          </Text>
        </View>

        <View style={styles.actions}>
          <Pressable
            style={({ pressed }) => [
              styles.pillBtn,
              voiceRepliesEnabled
                ? { borderColor: accent + '66', backgroundColor: accent + '1C' }
                : { borderColor: SakuraColors.lineStrong, backgroundColor: SakuraColors.panel },
              pressed && { opacity: 0.78 },
            ]}
            onPress={() => {
              haptic();
              void updateSettings({ voiceRepliesEnabled: !voiceRepliesEnabled });
            }}>
            {voiceRepliesEnabled ? (
              <Volume2 size={14} color={accent} />
            ) : (
              <VolumeX size={14} color={SakuraColors.inkDim} />
            )}
            <Text
              style={[
                styles.pillText,
                { color: voiceRepliesEnabled ? accent : SakuraColors.inkDim },
              ]}>
              {voiceRepliesEnabled ? 'Голос' : 'Текст'}
            </Text>
          </Pressable>

          <Pressable
            style={({ pressed }) => [styles.iconBtn, pressed && { opacity: 0.7 }]}
            onPress={() => {
              haptic();
              void loadHistory();
            }}>
            <RefreshCw size={15} color={isLoadingHistory ? accent : SakuraColors.inkDim} />
          </Pressable>
        </View>
      </View>

      {!isConnected && (
        <Pressable
          style={[styles.banner, needsPairing ? styles.bannerPairing : styles.bannerWarn]}
          onPress={() => router.push('/(tabs)/settings' as any)}>
          {needsPairing ? (
            <KeyRound size={14} color={accent} />
          ) : (
            <WifiOff size={14} color={SakuraColors.warn} />
          )}
          <Text style={styles.bannerText} numberOfLines={1}>
            {needsPairing
              ? 'Нужно спаривание (/pair в Telegram) →'
              : linkInfo.reason || 'Нет связи · Настройки →'}
          </Text>
        </Pressable>
      )}

      {micError ? <Text style={styles.micError}>{micError}</Text> : null}

      <View style={styles.listWrap}>
        <FlatList
          ref={flatListRef}
          data={messages}
          keyExtractor={keyExtractor}
          renderItem={renderMessageItem}
          initialNumToRender={16}
          maxToRenderPerBatch={12}
          updateCellsBatchingPeriod={28}
          windowSize={7}
          removeClippedSubviews={Platform.OS === 'android'}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="interactive"
          contentContainerStyle={messages.length === 0 ? styles.emptyContainer : styles.listContent}
          style={styles.list}
          ListEmptyComponent={
            <View style={styles.emptyBox}>
              <View style={[styles.emptyIcon, { borderColor: accent + '44' }]}>
                <MessageCircleHeart size={28} color={accent} />
              </View>
              <Text style={styles.emptyTitle}>Начни диалог с Сакурой</Text>
              <Text style={styles.emptySub}>
                Напиши сообщение снизу или удерживай микрофон слева от поля
              </Text>
            </View>
          }
        />
        <LinearGradient
          pointerEvents="none"
          colors={['rgba(7, 5, 12, 0.92)', 'rgba(7, 5, 12, 0.0)']}
          style={styles.topFade}
        />
      </View>

      <InputToolbar
        onSendText={(t) => {
          void sendMessage(t, 'text');
        }}
        onVoiceStart={() => {
          void startRecording();
        }}
        onVoiceEnd={() => {
          void stopAndSend();
        }}
        isSending={isSending}
        showPrompts={isConnected && showQuickPrompts}
      />
    </>
  );

  return (
    <SafeAreaView style={styles.safeArea} edges={['top']} onLayout={handleLayout}>
      {Platform.OS === 'ios' ? (
        <KeyboardAvoidingView style={styles.flex1} behavior="padding" keyboardVerticalOffset={10}>
          {chatBody}
        </KeyboardAvoidingView>
      ) : (
        <View style={[styles.flex1, androidKbPad > 0 && { paddingBottom: androidKbPad }]}>
          {chatBody}
        </View>
      )}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: 'transparent',
  },
  flex1: {
    flex: 1,
  },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 14,
    paddingTop: 10,
    paddingBottom: 8,
  },
  titleChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 999,
    backgroundColor: SakuraColors.panel,
    borderWidth: 1,
    borderColor: SakuraColors.lineStrong,
    borderTopColor: SakuraColors.glassHighlight,
  },
  titleText: {
    fontFamily: SakuraFonts.sansBold,
    fontSize: 14,
    color: SakuraColors.ink,
  },
  dividerV: {
    width: 1,
    height: 12,
    backgroundColor: SakuraColors.lineStrong,
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: 3.5,
  },
  stateLabel: {
    fontFamily: SakuraFonts.sansSemi,
    fontSize: 11.5,
    color: SakuraColors.inkDim,
  },
  actions: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  pillBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 11,
    paddingVertical: 7,
    borderRadius: 999,
    borderWidth: 1,
    borderTopColor: SakuraColors.glassHighlight,
  },
  pillText: {
    fontFamily: SakuraFonts.sansBold,
    fontSize: 12,
  },
  iconBtn: {
    width: 34,
    height: 34,
    borderRadius: 17,
    backgroundColor: SakuraColors.panel,
    borderWidth: 1,
    borderColor: SakuraColors.lineStrong,
    alignItems: 'center',
    justifyContent: 'center',
  },
  banner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    marginHorizontal: 14,
    marginBottom: 4,
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 14,
    borderWidth: 1,
  },
  bannerPairing: {
    backgroundColor: SakuraColors.accentSoft,
    borderColor: SakuraColors.borderAccent,
  },
  bannerWarn: {
    backgroundColor: SakuraColors.warnSoft,
    borderColor: 'rgba(255, 189, 89, 0.38)',
  },
  bannerText: {
    flex: 1,
    fontSize: 12,
    fontWeight: '600',
    color: SakuraColors.ink,
  },
  micError: {
    color: SakuraColors.warn,
    fontSize: 12,
    textAlign: 'center',
    paddingTop: 4,
  },
  listWrap: {
    flex: 1,
    position: 'relative',
  },
  topFade: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    height: 22,
  },
  list: {
    flex: 1,
  },
  listContent: {
    paddingTop: 14,
    paddingBottom: 14,
  },
  emptyContainer: {
    flexGrow: 1,
    justifyContent: 'center',
    paddingHorizontal: 28,
  },
  emptyBox: {
    alignItems: 'center',
    gap: 10,
  },
  emptyIcon: {
    width: 60,
    height: 60,
    borderRadius: 30,
    backgroundColor: SakuraColors.panel,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 4,
  },
  emptyTitle: {
    fontFamily: SakuraFonts.sansBold,
    fontSize: 17,
    color: SakuraColors.ink,
  },
  emptySub: {
    fontFamily: SakuraFonts.sans,
    fontSize: 13,
    color: SakuraColors.inkDim,
    textAlign: 'center',
    lineHeight: 19,
  },
});
