// Контекст медиа: сторы плееров, звуковой движок, события ядра (media_command,
// audio_duck, media_settings, media_scan) и системные элементы Windows (mediaSession).
import { createContext, type ReactNode, useContext, useEffect, useMemo } from "react";
import { createStore, type StoreApi, useStore } from "zustand";

import type { CoreClient } from "../api/client";
import type { CoreEvent } from "../api/types";
import { bridge } from "../bridge";
import { acquireSingletonAudioEngine, type AudioEngine } from "./audioEngine";
import { createMusicStore, type MusicState, type MusicStore } from "./musicStore";
import type { MediaCommand, MediaSettings } from "./types";
import { createVideoStore, type VideoState, type VideoStore } from "./videoStore";

export interface MediaMeta {
  settings: MediaSettings | null;
  scan: { state: string; done?: number; total?: number; added?: number; removed?: number } | null;
  duck: { music: number; video: number };
  libraryVersion: number;     // растёт после сканирования — списки перезагружаются
}

interface Ctx {
  client: CoreClient;
  music: MusicStore;
  video: VideoStore;
  meta: StoreApi<MediaMeta>;
  engine: AudioEngine;
}

const MediaCtx = createContext<Ctx | null>(null);

/** Без Web Audio (тесты, jsdom) — движок-заглушка. */
class NullEngine implements AudioEngine {
  async load() {}
  preload() {}
  async switchTo() {}
  async play() {}
  pause() {}
  seek() {}
  setVolume() {}
  setMuted() {}
  setDuck() {}
  async setSinkId() {}
  onTime() {}
  onEnded() {}
  onError() {}
  onLevel() {}
}

function isMainWindowView(): boolean {
  if (typeof window === "undefined") return true;
  return !new URLSearchParams(window.location.search).get("view");
}

export function MediaProvider({ client, audioOwner, children }: {
  client: CoreClient;
  /** Единственный владелец аудио-движка (HtmlAudioEngine) и media_command — только главное окно!
   *  Вторичные окна (?view=orb, ?view=widget) НИКОГДА не воспроизводят дублирующий звук. */
  audioOwner?: boolean;
  children: ReactNode;
}) {
  const ownsAudio = audioOwner ?? isMainWindowView();
  const ctx = useMemo<Ctx>(() => {
    const engine: AudioEngine = !ownsAudio || typeof AudioContext === "undefined"
      ? new NullEngine()
      : acquireSingletonAudioEngine();
    const meta = createStore<MediaMeta>()(() => ({ settings: null, scan: null, duck: { music: 1, video: 1 },
                                                   libraryVersion: 0 }));
    const music = createMusicStore(client, engine);
    const video = createVideoStore(client);
    return { client, music, video, meta, engine };
  }, [client, ownsAudio]);

  // Подписка на события ядра строго в useEffect с отпиской — никаких «призрачных» обработчиков при StrictMode/HMR!
  useEffect(() => {
    const { music, video, meta, engine } = ctx;
    const offEv = client.onEvent((ev: CoreEvent) => {
      switch (ev.type) {
        case "media_command": {
          if (!ownsAudio) break;
          const c = ev as unknown as MediaCommand;
          if (c.player === "all") {
            if (music.getState().status === "playing") void music.getState().toggle();
            void video.getState().command("pause");
          } else if (c.player === "music") void music.getState().command(c.cmd, c.arg);
          else void video.getState().command(c.cmd, c.arg);
          break;
        }
        case "audio_duck": {
          if (!ownsAudio) break;
          const d = ev as unknown as { gains: { music: number; video: number }; ramp_ms: number };
          engine.setDuck(d.gains.music, d.ramp_ms);
          meta.setState({ duck: d.gains });
          break;
        }
        case "media_settings": {
          const s = (ev as unknown as { settings: MediaSettings }).settings;
          meta.setState({ settings: s });
          if (ownsAudio) music.getState().hydrateFromSettings(s);
          void bridge().media.setProxy(s.youtube_proxy ?? "");
          break;
        }
        case "media_scan": {
          const s = ev as unknown as MediaMeta["scan"];
          meta.setState((m) => ({ scan: s, libraryVersion: s?.state === "done" ? m.libraryVersion + 1 : m.libraryVersion }));
          break;
        }
        case "game_mode":
          // Игровой режим прячет мини-окно видео.
          if ((ev as unknown as { on: boolean }).on) video.getState().setMini(false);
          break;
      }
    });
    const offLink = typeof client.onLink === "function"
      ? client.onLink((state) => {
          // При обрыве связи с ядром снимаем ducking, чтобы музыка никогда не застряла приглушённой.
          if (state === "closed" && ownsAudio) {
            engine.setDuck(1.0, 400);
            meta.setState({ duck: { music: 1, video: 1 } });
          }
        })
      : () => {};
    return () => {
      offEv();
      offLink();
    };
  }, [client, ctx, ownsAudio]);

  // Медиаклавиши и системная плашка Windows (SMTC) для встроенной музыки (только в главном окне).
  useEffect(() => {
    if (!ownsAudio) return;
    const ms = typeof navigator !== "undefined" ? navigator.mediaSession : undefined;
    if (!ms) return;
    const m = ctx.music;
    ms.setActionHandler("play", () => void m.getState().toggle());
    ms.setActionHandler("pause", () => void m.getState().toggle());
    ms.setActionHandler("nexttrack", () => void m.getState().next());
    ms.setActionHandler("previoustrack", () => void m.getState().prev());
    ms.setActionHandler("seekto", (d) => d.seekTime != null && m.getState().seek(d.seekTime));
    return m.subscribe((s, prev) => {
      const t = s.current();
      if (t && (t !== prev.current() || s.cover !== prev.cover) && typeof MediaMetadata !== "undefined") {
        ms.metadata = new MediaMetadata({ title: t.title, artist: t.artist, album: t.album,
                                          artwork: s.cover ? [{ src: s.cover }] : [] });
      }
      if (s.status !== prev.status) ms.playbackState = s.status === "playing" ? "playing" : s.status === "paused" ? "paused" : "none";
    });
  }, [ctx]);

  return <MediaCtx.Provider value={ctx}>{children}</MediaCtx.Provider>;
}

function useCtx(): Ctx {
  const c = useContext(MediaCtx);
  if (!c) throw new Error("нет MediaProvider");
  return c;
}

export const useMediaClient = () => useCtx().client;
export const useMusic = <T,>(sel: (s: MusicState) => T): T => useStore(useCtx().music, sel);
export const useVideo = <T,>(sel: (s: VideoState) => T): T => useStore(useCtx().video, sel);
export const useMediaMeta = <T,>(sel: (s: MediaMeta) => T): T => useStore(useCtx().meta, sel);
export const useVideoStore = () => useCtx().video;
export const useMusicStore = () => useCtx().music;
