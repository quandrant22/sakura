/**
 * Sakura TTS Player:
 * - On Android: streams PCM16 24kHz chunks directly into native SakuraTtsPlayer (AudioTrack)
 *   from the very first packet (~120ms jitter buffer), with system AudioFocus
 *   (USAGE_ASSISTANT + AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK), live RMS audioLevel (0..1),
 *   and zero temporary WAV files on disk.
 * - On Web/iOS (or fallback): assembles WAV via expo-audio with setAudioModeAsync and
 *   strict cleanup of temporary sakura_tts_*.wav cache files.
 */

import { AudioPlayer, createAudioPlayer, setAudioModeAsync } from 'expo-audio';
import { Directory, File, Paths } from 'expo-file-system';
import { Platform } from 'react-native';
import {
  addTtsAudioLevelListener,
  addTtsStateListener,
  isNativeTtsAvailable,
  nativeTtsFeedChunk,
  nativeTtsFinishTurn,
  nativeTtsStop,
} from '../../modules/sakura-wake';

function base64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    out[i] = bin.charCodeAt(i);
  }
  return out;
}

function buildWav(pcmBytes: Uint8Array, sampleRate = 24000): Uint8Array {
  const numChannels = 1;
  const bitsPerSample = 16;
  const byteRate = (sampleRate * numChannels * bitsPerSample) / 8;
  const blockAlign = (numChannels * bitsPerSample) / 8;
  const dataSize = pcmBytes.length;
  const wav = new Uint8Array(44 + dataSize);
  const view = new DataView(wav.buffer);

  const writeAscii = (off: number, s: string) => {
    for (let i = 0; i < s.length; i++) wav[off + i] = s.charCodeAt(i);
  };

  writeAscii(0, 'RIFF');
  view.setUint32(4, 36 + dataSize, true);
  writeAscii(8, 'WAVE');
  writeAscii(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, byteRate, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, bitsPerSample, true);
  writeAscii(36, 'data');
  view.setUint32(40, dataSize, true);
  wav.set(pcmBytes, 44);
  return wav;
}

function purgeStaleTtsCacheFiles() {
  if (Platform.OS === 'web') return;
  try {
    const dir = new Directory(Paths.cache);
    for (const entry of dir.list()) {
      if (entry instanceof File && entry.name.startsWith('sakura_tts_') && entry.name.endsWith('.wav')) {
        try {
          entry.delete();
        } catch {}
      }
    }
  } catch {}
}

class TtsPlayerService {
  private chunks: Uint8Array[] = [];
  private sampleRate = 24000;
  private activeTurnId: string | null = null;
  private player: AudioPlayer | null = null;
  private activeTempFile: File | null = null;
  private activeBlobUrl: string | null = null;
  private statusSub: { remove: () => void } | null = null;
  private nativeStateSub: { remove: () => void } | null = null;
  private nativeLevelSub: { remove: () => void } | null = null;
  private nativeStreamActive = false;
  private nativeDuckMusic = true;
  private onSpeakingChange: ((speaking: boolean) => void) | null = null;
  private onDuckMusic: ((duck: boolean) => void) | null = null;
  private onAudioLevel: ((level: number) => void) | null = null;

  constructor() {
    purgeStaleTtsCacheFiles();
    this.bindNativeListeners();
  }

  private bindNativeListeners() {
    if (Platform.OS !== 'android' || !isNativeTtsAvailable()) return;
    if (!this.nativeStateSub) {
      this.nativeStateSub = addTtsStateListener((ev) => {
        const speaking = Boolean(ev.speaking);
        if (this.nativeDuckMusic) {
          this.onDuckMusic?.(speaking);
        }
        this.onSpeakingChange?.(speaking);
        if (!speaking) {
          this.onAudioLevel?.(0);
        }
      });
    }
    if (!this.nativeLevelSub) {
      this.nativeLevelSub = addTtsAudioLevelListener((ev) => {
        const lvl = Number.isFinite(ev.level) ? Math.max(0, Math.min(1, ev.level)) : 0;
        this.onAudioLevel?.(lvl);
      });
    }
  }

  setCallbacks(opts: {
    onSpeakingChange?: (speaking: boolean) => void;
    onDuckMusic?: (duck: boolean) => void;
    onAudioLevel?: (level: number) => void;
  }) {
    this.onSpeakingChange = opts.onSpeakingChange || null;
    this.onDuckMusic = opts.onDuckMusic || null;
    this.onAudioLevel = opts.onAudioLevel || null;
    this.bindNativeListeners();
  }

  feedChunk(
    audioB64: string,
    sampleRate = 24000,
    turnId?: string,
    opts?: { speed?: number; duckMusic?: boolean }
  ) {
    if (!audioB64) return;
    if (turnId && this.activeTurnId && turnId !== this.activeTurnId) {
      this.chunks = [];
    }
    this.activeTurnId = turnId || this.activeTurnId;
    this.sampleRate = sampleRate || 24000;

    if (Platform.OS === 'android' && isNativeTtsAvailable()) {
      this.bindNativeListeners();
      this.nativeDuckMusic = opts?.duckMusic ?? true;
      const fed = nativeTtsFeedChunk(
        audioB64,
        this.sampleRate,
        this.activeTurnId,
        opts?.speed ?? 1.0
      );
      if (fed) {
        this.nativeStreamActive = true;
        return;
      }
    }

    try {
      this.chunks.push(base64ToBytes(audioB64));
    } catch {}
  }

  async finishTurn(opts: { enabled: boolean; speed?: number; duckMusic?: boolean; turnId?: string }) {
    const turnId = opts.turnId ?? this.activeTurnId;

    if (this.nativeStreamActive) {
      this.nativeStreamActive = false;
      this.chunks = [];
      this.activeTurnId = null;
      if (!opts.enabled) {
        nativeTtsStop();
      } else {
        nativeTtsFinishTurn(turnId ?? null);
      }
      return;
    }

    const parts = this.chunks;
    const sr = this.sampleRate;
    this.chunks = [];
    this.activeTurnId = null;

    if (!opts.enabled || parts.length === 0) {
      return;
    }

    let totalLen = 0;
    for (const p of parts) totalLen += p.length;
    if (totalLen < 64) return;

    const pcm = new Uint8Array(totalLen);
    let offset = 0;
    for (const p of parts) {
      pcm.set(p, offset);
      offset += p.length;
    }

    const wav = buildWav(pcm, sr);

    try {
      if (Platform.OS !== 'web') {
        try {
          await setAudioModeAsync({
            allowsRecording: false,
            playsInSilentMode: true,
            shouldPlayInBackground: true,
            interruptionMode: 'duckOthers',
          });
        } catch {}
      }

      let uri: string;
      let tempFile: File | null = null;
      let blobUrl: string | null = null;
      if (Platform.OS === 'web') {
        const blob = new Blob([wav.buffer as ArrayBuffer], { type: 'audio/wav' });
        blobUrl = URL.createObjectURL(blob);
        uri = blobUrl;
      } else {
        tempFile = new File(Paths.cache, `sakura_tts_${Date.now()}.wav`);
        tempFile.write(wav);
        uri = tempFile.uri;
      }

      this.stop();
      this.activeTempFile = tempFile;
      this.activeBlobUrl = blobUrl;
      if (opts.duckMusic) this.onDuckMusic?.(true);
      this.onSpeakingChange?.(true);

      const player = createAudioPlayer({ uri }, { updateInterval: 250 });
      if (opts.speed && opts.speed !== 1.0) {
        try {
          player.setPlaybackRate(opts.speed);
        } catch {}
      }

      this.player = player;
      this.statusSub = player.addListener('playbackStatusUpdate', (status) => {
        if (status.didJustFinish) {
          this.onSpeakingChange?.(false);
          this.onAudioLevel?.(0);
          if (opts.duckMusic) this.onDuckMusic?.(false);
          this.stop();
        }
      });

      player.play();
    } catch (e) {
      console.warn('[TtsPlayer] playback failed:', e);
      this.onSpeakingChange?.(false);
      this.onAudioLevel?.(0);
      if (opts.duckMusic) this.onDuckMusic?.(false);
      this.cleanupTempResources();
    }
  }

  private cleanupTempResources() {
    if (this.activeTempFile) {
      try {
        this.activeTempFile.delete();
      } catch {}
      this.activeTempFile = null;
    }
    if (this.activeBlobUrl && Platform.OS === 'web') {
      try {
        URL.revokeObjectURL(this.activeBlobUrl);
      } catch {}
      this.activeBlobUrl = null;
    }
  }

  stop() {
    if (this.nativeStreamActive || (Platform.OS === 'android' && isNativeTtsAvailable())) {
      this.nativeStreamActive = false;
      nativeTtsStop();
    }
    try {
      this.statusSub?.remove();
      this.statusSub = null;
      this.player?.remove();
      this.player = null;
    } catch {}
    this.cleanupTempResources();
  }
}

export const ttsPlayer = new TtsPlayerService();
