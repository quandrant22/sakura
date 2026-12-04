/**
 * useVoiceRecorder — Singleton Hold-to-Talk и Hands-Free запись речи через expo-audio (SDK 58).
 *
 * Wave M1 fix: единый экземпляр AudioModule.AudioRecorder + общий Zustand store вместо 3
 * независимых инстансов рекордера в _layout / index / chat, плюс трансляция micAudioLevel (0..1).
 */

import {
  AudioModule,
  type AudioRecorder,
  getRecordingPermissionsAsync,
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
} from 'expo-audio';
import { File } from 'expo-file-system';
import { Platform } from 'react-native';
import { create } from 'zustand';
import { stopWakeWord } from '../../modules/sakura-wake';
import { useChatStore } from '../stores/useChatStore';
import { useMusicStore } from '../stores/useMusicStore';
import { useWakeControlStore } from './useWakeControlStore';

function uint8ToBase64(bytes: Uint8Array): string {
  const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  let out = '';
  for (let i = 0; i < bytes.length; i += 3) {
    const b0 = bytes[i];
    const has1 = i + 1 < bytes.length;
    const has2 = i + 2 < bytes.length;
    const b1 = has1 ? bytes[i + 1] : 0;
    const b2 = has2 ? bytes[i + 2] : 0;
    out += chars[b0 >> 2];
    out += chars[((b0 & 3) << 4) | (b1 >> 4)];
    out += has1 ? chars[((b1 & 15) << 2) | (b2 >> 6)] : '=';
    out += has2 ? chars[b2 & 63] : '=';
  }
  return out;
}

interface VoiceRecorderStore {
  isRecording: boolean;
  micError: string | null;
  micAudioLevel: number;
  startRecording: () => Promise<boolean>;
  stopAndSend: () => Promise<void>;
  recordWithAutoSilence: (maxMs?: number, silenceMs?: number) => Promise<void>;
}

let sharedRecorder: AudioRecorder | null = null;
let activeFlag = false;
let vadTimer: ReturnType<typeof setInterval> | null = null;

function getSharedRecorder(): AudioRecorder {
  if (!sharedRecorder) {
    sharedRecorder = new AudioModule.AudioRecorder({
      ...RecordingPresets.HIGH_QUALITY,
      isMeteringEnabled: true,
    });
  }
  return sharedRecorder;
}

function clearVadTimer() {
  if (vadTimer) {
    clearInterval(vadTimer);
    vadTimer = null;
  }
}

export const useVoiceRecorderStore = create<VoiceRecorderStore>((set, get) => ({
  isRecording: false,
  micError: null,
  micAudioLevel: 0,

  startRecording: async (): Promise<boolean> => {
    set({ micError: null });
    if (Platform.OS === 'web') {
      set({ micError: 'Голосовой ввод доступен в приложении на телефоне' });
      return false;
    }
    if (activeFlag) return true;

    try {
      const perm = await getRecordingPermissionsAsync();
      let granted = perm.granted;
      if (!granted) {
        const req = await requestRecordingPermissionsAsync();
        granted = req.granted;
      }
      if (!granted) {
        set({ micError: 'Нет доступа к микрофону' });
        return false;
      }

      useWakeControlStore.getState().setMicBusy(true);
      await stopWakeWord();
      await useMusicStore.getState().duckVolume(true);

      await setAudioModeAsync({
        allowsRecording: true,
        playsInSilentMode: true,
        shouldPlayInBackground: true,
        interruptionMode: 'duckOthers',
      });
      const rec = getSharedRecorder();
      await rec.prepareToRecordAsync();
      rec.record();
      activeFlag = true;
      set({ isRecording: true, micAudioLevel: 0 });
      useChatStore.getState().setSakuraState('listening');
      return true;
    } catch (e: any) {
      activeFlag = false;
      set({
        isRecording: false,
        micAudioLevel: 0,
        micError: e?.message || 'Ошибка запуска микрофона',
      });
      useChatStore.getState().setSakuraState('idle');
      useWakeControlStore.getState().setMicBusy(false);
      await useMusicStore.getState().duckVolume(false);
      return false;
    }
  },

  stopAndSend: async () => {
    clearVadTimer();
    if (!activeFlag) return;
    activeFlag = false;
    set({ isRecording: false, micAudioLevel: 0 });
    useChatStore.getState().setSakuraState('thinking');

    const rec = getSharedRecorder();
    try {
      await rec.stop();
    } catch {}

    try {
      await setAudioModeAsync({
        allowsRecording: false,
        playsInSilentMode: true,
        shouldPlayInBackground: true,
        interruptionMode: 'duckOthers',
      });
    } catch {}

    await useMusicStore.getState().duckVolume(false);
    const uri = rec.uri;
    if (!uri) {
      useChatStore.getState().setSakuraState('idle');
      useWakeControlStore.getState().setMicBusy(false);
      return;
    }

    try {
      const file = new File(uri);
      const buf = await file.arrayBuffer();
      if (buf.byteLength < 800) {
        useChatStore.getState().setSakuraState('idle');
        useWakeControlStore.getState().setMicBusy(false);
        return;
      }
      const b64 = uint8ToBase64(new Uint8Array(buf));
      const res = await useChatStore.getState().sendVoiceAudioBase64(b64, 'audio/mp4', 'voice_wake');
      if (!res.transcript) {
        set({ micError: 'Речь не распознана' });
      }
      try {
        file.delete();
      } catch {}
    } catch (e: any) {
      useChatStore.getState().setSakuraState('idle');
      set({ micError: e?.message || 'Не удалось отправить голос' });
    } finally {
      useWakeControlStore.getState().setMicBusy(false);
    }
  },

  recordWithAutoSilence: async (maxMs = 8500, silenceMs = 1250) => {
    const startedOk = await get().startRecording();
    if (!startedOk) return;

    clearVadTimer();
    const rec = getSharedRecorder();
    const startedAt = Date.now();
    let lastSpeechAt = Date.now();
    let heardSpeech = false;

    vadTimer = setInterval(() => {
      if (!activeFlag) {
        clearVadTimer();
        return;
      }
      const now = Date.now();
      const elapsed = now - startedAt;

      let level = -160;
      try {
        const st = rec.getStatus();
        if (typeof st.metering === 'number') {
          level = st.metering;
        }
      } catch {}

      // Normalize dBFS (-60..0) into 0..1 for Orb reactivity
      const normLevel = Math.max(0, Math.min(1, (level + 55) / 48));
      set({ micAudioLevel: normLevel });

      if (level > -38) {
        heardSpeech = true;
        lastSpeechAt = now;
      }

      const quietFor = now - lastSpeechAt;
      const shouldStop =
        elapsed >= maxMs ||
        (heardSpeech && quietFor >= silenceMs && elapsed >= 900) ||
        (!heardSpeech && elapsed >= 4200);

      if (shouldStop) {
        clearVadTimer();
        void get().stopAndSend();
      }
    }, 160);
  },
}));

export function useVoiceRecorder() {
  const isRecording = useVoiceRecorderStore((s) => s.isRecording);
  const micError = useVoiceRecorderStore((s) => s.micError);
  const micAudioLevel = useVoiceRecorderStore((s) => s.micAudioLevel);
  const startRecording = useVoiceRecorderStore((s) => s.startRecording);
  const stopAndSend = useVoiceRecorderStore((s) => s.stopAndSend);
  const recordWithAutoSilence = useVoiceRecorderStore((s) => s.recordWithAutoSilence);

  return {
    isRecording,
    micError,
    micAudioLevel,
    startRecording,
    stopAndSend,
    recordWithAutoSilence,
  };
}
