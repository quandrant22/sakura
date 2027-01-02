// Стор музыкального плеера: очередь, воспроизведение, команды голосом (media_command),
// отчёт ядру о состоянии (media_state → current_track для сервера), уровень звука.
import { createStore } from "zustand";

import type { CoreClient } from "../api/client";
import { CoreError } from "../api/types";
import type { AudioEngine } from "./audioEngine";
import * as Q from "./queue";
import { fromLibrary, type LibraryTrack, type LyricLine, type PlayStatus, type Track, type YandexShow } from "./types";

const WAVE = "user:onyourwave";
/** Сколько треков станции должно оставаться впереди, прежде чем подгрузить следующую порцию. */
const STATION_LOW_WATER = 2;

interface StationBatch { items: Track[]; batch_id?: string | null }
interface YandexPlay {
  tracks: Track[];
  station?: string | null;
  batch_id?: string | null;
  shuffle?: boolean;
  start_index?: number;
}
interface YandexEnqueue { tracks: Track[]; next?: boolean }

export interface MusicState {
  queue: Q.Queue;
  status: PlayStatus;
  position: number;
  duration: number;
  volume: number;           // 0..1
  muted: boolean;
  crossfade: number;        // секунды
  sinkId: string;
  cover: string | null;
  error: string | null;
  /** Станция Яндекса, которая продолжает очередь сама («Моя волна», радио по треку). */
  station: { id: string; batchId: string | null } | null;
  /** Последняя команда Сакуры показать экран Яндекс.Музыки. */
  yandexShow: YandexShow | null;
  /** Треки из «Мне нравится» — чтобы кнопка лайка показывала настоящее состояние. */
  likedIds: ReadonlySet<Track["id"]>;

  playTracks(tracks: Track[], start?: number): Promise<void>;
  playStation(station: string): Promise<void>;
  enqueue(tracks: Track[], next?: boolean): Promise<void>;
  setYandexShow(show: YandexShow | null): void;
  toggleLike(): Promise<void>;
  toggleLikeTrack(t: Track): Promise<void>;
  showLyrics(): Promise<void>;
  playAt(index: number): Promise<void>;
  toggle(): Promise<void>;
  next(auto?: boolean): Promise<void>;
  /** «Назад» как в обычных плеерах: дальше 3 с — в начало трека, иначе предыдущий. */
  prev(): Promise<void>;
  /** Всегда предыдущий трек (голосом «предыдущий трек», двойной клик). */
  prevTrack(): Promise<void>;
  seek(t: number): void;
  seekBy(d: number): void;
  setVolume(v: number): void;
  volumeBy(pct: number): void;
  toggleMute(): void;
  toggleShuffle(): void;
  cycleRepeat(): void;
  move(from: number, to: number): void;
  playNext(t: Track): void;
  remove(i: number): void;
  setCrossfade(s: number): void;
  setSinkId(id: string): Promise<void>;
  hydrateFromSettings(s: { music_volume?: number; music_muted?: boolean; music_shuffle?: boolean; music_repeat?: "off" | "all" | "one"; crossfade_s?: number }): void;
  like(): Promise<void>;
  dislike(): Promise<void>;
  command(cmd: string, arg?: unknown): Promise<void>;
  current(): Track | null;
}

const REPORT_EVERY_MS = 5000;
export const DEFAULT_MUSIC_VOLUME = 0.5;
const VOLUME_SAVE_DEBOUNCE_MS = 300;
const PREFETCH_BEFORE_END_S = 18;
const MAX_CONSECUTIVE_ERRORS = 5;

export function createMusicStore(client: CoreClient, engine: AudioEngine) {
  let lastReport = 0;
  let nearEndArmed = true;
  let stationLoading = false;
  let likesLoaded = false;
  let volSaveTimer: ReturnType<typeof setTimeout> | undefined;
  let pendingVol: number | null = null;
  let playSeq = 0;
  let prefetchedForSeq = -1;
  let consecutiveErrors = 0;
  let retriedTrackKey: string | null = null;

  // Применяем безопасный дефолт (50%) к движку сразу до любого воспроизведения.
  engine.setVolume(DEFAULT_MUSIC_VOLUME);
  engine.setMuted(false);

  const persistSetting = (key: string, value: unknown) => {
    void client.call("media_settings", { key, value }).catch(() => {});
  };
  const flushVolumeSave = () => {
    if (volSaveTimer) {
      clearTimeout(volSaveTimer);
      volSaveTimer = undefined;
    }
    if (pendingVol !== null) {
      const v = pendingVol;
      pendingVol = null;
      persistSetting("music_volume", v);
    }
  };
  const scheduleVolumeSave = (vol: number, immediate = false) => {
    pendingVol = Math.round(vol * 1000) / 1000;
    if (immediate) {
      flushVolumeSave();
      return;
    }
    if (volSaveTimer) clearTimeout(volSaveTimer);
    volSaveTimer = setTimeout(flushVolumeSave, VOLUME_SAVE_DEBOUNCE_MS);
  };
  if (typeof window !== "undefined") {
    window.addEventListener("beforeunload", flushVolumeSave);
    window.addEventListener("pagehide", flushVolumeSave);
  }

  const store = createStore<MusicState>()((set, get) => {
    const current = () => {
      const q = get().queue;
      return q.index >= 0 ? q.items[q.index] ?? null : null;
    };

    async function srcFor(t: Track, opts?: { fresh?: boolean; prefetch?: boolean }): Promise<{ src: string; cover: string | null }> {
      if (t.source === "yandex") {
        const payload: Record<string, unknown> = { op: "stream", id: t.id };
        if (opts?.fresh) payload.fresh = true;
        if (opts?.prefetch) payload.prefetch = true;
        const r = await client.call<{ src: string }>("media_yandex", payload);
        return { src: r.src, cover: t.cover ?? null };
      }
      const r = await client.call<{ src: string; cover: string | null }>("media_urls", { track_id: t.id });
      return { src: r.src, cover: r.cover };
    }

    function report(newTrack = false) {
      const t = current();
      const s = get();
      lastReport = Date.now();
      void client.call("media_state", {
        player: "music", status: s.status, source: t?.source ?? "", title: t?.title ?? "",
        artist: t?.artist ?? "", album: t?.album ?? "", position: s.position, duration: s.duration,
        track_id: t && t.source === "local" ? t.id : null, new_track: newTrack,
        ym_id: t && t.source === "yandex" ? t.id : null,
      }).catch(() => {});
    }

    /** Станция учится на прослушиваниях; сбой отзыва не должен мешать музыке. */
    function feedback(event: "trackStarted" | "trackFinished" | "skip", t: Track | null, played = 0) {
      const st = get().station;
      if (!st || !t || t.source !== "yandex") return;
      void client.call("media_yandex", { op: "feedback", station: st.id, event, id: t.id, played,
                                         batch_id: st.batchId }).catch(() => {});
    }

    /** Впереди мало треков — подгрузить следующую порцию станции. */
    async function topUpStation() {
      const st = get().station;
      const q = get().queue;
      // Впереди считаем по порядку игры: при перемешивании он не совпадает с порядком списка.
      const ahead = q.order.length - 1 - q.order.indexOf(q.index);
      if (!st || stationLoading || ahead > STATION_LOW_WATER) return;
      stationLoading = true;
      try {
        const last = q.items[q.items.length - 1];
        const r = await client.call<StationBatch>("media_yandex", { op: "station", station: st.id, after: last?.id });
        if (get().station?.id !== st.id) return;   // пока ждали, включили другое
        const known = new Set(get().queue.items.map((t) => t.id));
        const fresh = (r.items ?? []).filter((t) => !known.has(t.id));
        if (fresh.length) set({ queue: Q.append(get().queue, fresh), station: { id: st.id, batchId: r.batch_id ?? st.batchId } });
        void preloadNext();
      } catch {
        // сеть вернётся — попробуем на следующем треке
      } finally {
        stationLoading = false;
      }
    }

    async function preloadNext(prefetch = true) {
      const q = get().queue;
      const n = Q.nextIndex(q, true);
      const t = n >= 0 ? q.items[n] : undefined;
      if (!t || n === q.index) return engine.preload(null);
      try {
        engine.preload((await srcFor(t, { prefetch })).src);
      } catch {
        engine.preload(null);
      }
    }

    function markLiked(id: Track["id"], on: boolean) {
      const ids = new Set(get().likedIds);
      if (on) ids.add(id); else ids.delete(id);
      set({ likedIds: ids });
    }

    async function loadLikes() {
      if (likesLoaded) return;
      likesLoaded = true;
      try {
        const r = await client.call<{ ids?: string[] }>("media_yandex", { op: "likes" });
        set({ likedIds: new Set([...(r?.ids ?? []), ...get().likedIds]) });
      } catch {
        likesLoaded = false;   // сеть вернётся — загрузим на следующем треке
      }
    }

    async function handlePlaybackFailure(index: number, t: Track, message: string, seq: number) {
      if (seq !== playSeq) return;
      const trackKey = `${index}:${String(t.id)}`;
      // 1 автоматический ретрай со свежей ссылкой (fresh=true) для защиты от 403/410 и сетевых обрывов.
      if (t.source === "yandex" && retriedTrackKey !== trackKey) {
        retriedTrackKey = trackKey;
        await start(index, 0, { fresh: true, keepRetryState: true });
        return;
      }
      consecutiveErrors += 1;
      if (consecutiveErrors >= MAX_CONSECUTIVE_ERRORS) {
        engine.pause();
        set({ status: "stopped", error: `${message} (слишком много ошибок подряд)` });
        report();
        return;
      }
      set({ error: message });
      const nextIdx = Q.nextIndex(get().queue, true);
      if (nextIdx >= 0 && nextIdx !== index) {
        await start(nextIdx, 0, { keepErrorCount: true });
      } else {
        engine.pause();
        set({ status: "stopped", error: message });
        report();
      }
    }

    async function start(index: number, crossfade = 0, opts?: { fresh?: boolean; keepRetryState?: boolean; keepErrorCount?: boolean }) {
      const q = get().queue;
      const t = q.items[index];
      if (!t) return;
      const mySeq = ++playSeq;
      prefetchedForSeq = -1;
      if (!opts?.keepRetryState) retriedTrackKey = null;
      if (!opts?.keepErrorCount && !opts?.keepRetryState) consecutiveErrors = 0;
      if (t.source === "yandex") void loadLikes();
      set({ queue: { ...q, index }, error: null, position: 0, duration: t.duration ?? 0 });
      try {
        // Гарантируем применение актуальной громкости/mute к аудио-бэкенду ДО старта трека (0 мс хлопка).
        engine.setVolume(get().volume);
        engine.setMuted(get().muted);
        const { src, cover } = await srcFor(t, { fresh: opts?.fresh });
        if (mySeq !== playSeq) return; // за время ожидания уже запустили другой трек
        set({ cover });
        if (crossfade > 0 || get().status === "playing") await engine.switchTo(src, crossfade);
        else await engine.load(src);
        if (mySeq !== playSeq) return;
        consecutiveErrors = 0;
        retriedTrackKey = null;
        set({ status: "playing" });
        nearEndArmed = true;
        report(true);
        feedback("trackStarted", t);
        // Не открываем поток следующего трека на 0-й секунде (CDN-ссылки Яндекса протухают!):
        // локальные файлы можно предзагружать сразу, а Яндекс-ссылки — за ~18с до конца в onTime.
        if (t.source !== "yandex") void preloadNext(false);
        void topUpStation();
      } catch (e) {
        if (mySeq !== playSeq) return;
        const msg = e instanceof CoreError && e.code === "yandex_unavailable"
          ? `${e.message}. Используйте внешний плеер.` : e instanceof Error ? e.message : "Не удалось воспроизвести";
        if (e instanceof CoreError && e.code === "yandex_unavailable") {
          set({ status: "stopped", error: msg });
          report();
          return;
        }
        await handlePlaybackFailure(index, t, msg, mySeq);
      }
    }

    engine.onTime((position, duration) => {
      set({ position, duration: duration || get().duration });
      const s = get();
      const effDuration = duration || s.duration;
      // Just-in-Time pre-fetch свежей ссылки для следующего трека за ~18 с до конца текущего.
      if (
        s.status === "playing" &&
        effDuration > 0 &&
        effDuration - position <= PREFETCH_BEFORE_END_S &&
        prefetchedForSeq !== playSeq
      ) {
        prefetchedForSeq = playSeq;
        void preloadNext(true);
      }
      // Плавный переход: стартуем следующий за crossfade секунд до конца.
      if (s.crossfade > 0 && nearEndArmed && effDuration > 0 && effDuration - position <= s.crossfade) {
        const n = Q.nextIndex(s.queue, true);
        if (n >= 0 && n !== s.queue.index) {
          nearEndArmed = false;
          feedback("trackFinished", current(), position);
          void start(n, s.crossfade);
        }
      }
      if (Date.now() - lastReport >= REPORT_EVERY_MS) report();
    });
    engine.onEnded(() => {
      if (get().crossfade > 0 && !nearEndArmed) return; // уже ушли на следующий
      void get().next(true);
    });
    engine.onError((message) => {
      const q = get().queue;
      const t = q.index >= 0 ? q.items[q.index] : null;
      if (t) {
        void handlePlaybackFailure(q.index, t, message, playSeq);
      } else {
        set({ error: message });
      }
    });
    engine.onLevel((bars) => {
      if (get().status === "playing") void client.call("media_level", { bars }).catch(() => {});
    });

    return {
      queue: Q.emptyQueue(),
      status: "stopped",
      position: 0,
      duration: 0,
      volume: DEFAULT_MUSIC_VOLUME,
      muted: false,
      crossfade: 0,
      sinkId: "default",
      cover: null,
      error: null,
      station: null,
      yandexShow: null,
      likedIds: new Set<Track["id"]>(),

      current,

      async playTracks(tracks, startAt = 0) {
        set({ queue: Q.setItems(get().queue, tracks, startAt), station: null });
        await start(get().queue.index);
      },
      async playStation(station) {
        try {
          const r = await client.call<StationBatch>("media_yandex", { op: "station", station });
          if (!r.items?.length) return set({ error: "Станция пока пуста" });
          set({ queue: Q.setItems({ ...get().queue, shuffle: false }, r.items, 0),
                station: { id: station, batchId: r.batch_id ?? null } });
          await start(0);
        } catch (e) {
          set({ error: e instanceof Error ? e.message : "Станция недоступна" });
        }
      },
      async enqueue(tracks, next = false) {
        if (!tracks.length) return;
        if (get().queue.index < 0) return get().playTracks(tracks);
        if (next) {
          let q = get().queue;
          for (const t of [...tracks].reverse()) q = Q.playNext(q, t);
          set({ queue: q });
        } else {
          set({ queue: Q.append(get().queue, tracks) });
        }
        void preloadNext();
      },
      setYandexShow: (show) => set({ yandexShow: show }),
      async toggleLike() {
        const t = current();
        if (!t || t.source !== "yandex") return get().like();
        return get().toggleLikeTrack(t);
      },
      async toggleLikeTrack(t: Track) {
        if (t.source !== "yandex") return;
        const on = !get().likedIds.has(t.id);
        markLiked(t.id, on);
        try {
          await client.call("media_yandex", on ? { op: "like", id: t.id, on: true } : { op: "unlike", id: t.id });
        } catch (e) {
          markLiked(t.id, !on);
          set({ error: e instanceof Error ? e.message : "Лайк не сохранился" });
        }
      },
      async showLyrics() {
        const t = current();
        if (!t || t.source !== "yandex") return;
        try {
          const r = await client.call<{ synced?: boolean; lines?: LyricLine[]; text?: string | null }>(
            "media_yandex", { op: "lyrics_synced", id: t.id },
          );
          if (r?.text || r?.lines?.length) {
            set({
              yandexShow: {
                view: "lyrics",
                title: `${t.title}${t.artist ? ` — ${t.artist}` : ""}`,
                text: r.text ?? r.lines?.map((l) => l.text).join("\n") ?? "",
                synced: Boolean(r.synced && r.lines?.length),
                lines: r.lines ?? [],
              },
            });
          } else {
            set({ error: "У этой песни нет текста" });
          }
        } catch (e) {
          set({ error: e instanceof Error ? e.message : "Текст недоступен" });
        }
      },
      playAt: (i) => start(i),

      async toggle() {
        const s = get();
        if (s.status === "playing") {
          engine.pause();
          set({ status: "paused" });
          report();
        } else if (s.queue.index >= 0) {
          if (s.status === "stopped") return start(s.queue.index);
          await engine.play();
          set({ status: "playing" });
          report();
        }
      },

      async next(auto = false) {
        feedback(auto ? "trackFinished" : "skip", current(), get().position);
        // Станция не кончается: порция могла не успеть подгрузиться к концу трека.
        if (Q.nextIndex(get().queue, auto) < 0 && get().station) await topUpStation();
        const n = Q.nextIndex(get().queue, auto);
        if (n < 0) {
          engine.pause();
          set({ status: "stopped", position: 0 });
          report();
          return;
        }
        if (auto && n === get().queue.index) {
          engine.seek(0);
          await engine.play();
          return;
        }
        await start(n);
      },

      async prev() {
        if (get().position > 3) return get().seek(0);
        return get().prevTrack();
      },

      async prevTrack() {
        const p = Q.prevIndex(get().queue);
        if (p >= 0) await start(p);
        else get().seek(0);
      },

      seek(t) {
        engine.seek(t);
        set({ position: t });
        report();
      },
      seekBy(d) {
        get().seek(Math.max(0, get().position + d));
      },
      setVolume(v) {
        const vol = Math.max(0, Math.min(1, v));
        engine.setVolume(vol);
        set({ volume: vol });
        scheduleVolumeSave(vol, false);
      },
      volumeBy(pct) {
        const vol = Math.max(0, Math.min(1, get().volume + pct / 100));
        engine.setVolume(vol);
        set({ volume: vol });
        scheduleVolumeSave(vol, true);
      },
      toggleMute() {
        const next = !get().muted;
        engine.setMuted(next);
        set({ muted: next });
        persistSetting("music_muted", next);
      },
      toggleShuffle() {
        const next = !get().queue.shuffle;
        set({ queue: Q.setShuffle(get().queue, next) });
        persistSetting("music_shuffle", next);
        void preloadNext();
      },
      cycleRepeat() {
        const next = Q.cycleRepeat(get().queue.repeat);
        set({ queue: { ...get().queue, repeat: next } });
        persistSetting("music_repeat", next);
        void preloadNext();
      },
      move(from, to) {
        set({ queue: Q.move(get().queue, from, to) });
        void preloadNext();
      },
      playNext(t) {
        set({ queue: Q.playNext(get().queue, t) });
        void preloadNext();
      },
      remove(i) {
        const wasCurrent = i === get().queue.index;
        set({ queue: Q.removeAt(get().queue, i) });
        if (wasCurrent && get().queue.index >= 0 && get().status === "playing") void start(get().queue.index);
        else void preloadNext();
      },
      setCrossfade(s) {
        set({ crossfade: Math.max(0, Math.min(12, s)) });
      },
      async setSinkId(id) {
        await engine.setSinkId(id);
        set({ sinkId: id });
      },
      hydrateFromSettings(s) {
        // Подтягиваем сохранённое состояние с ядра БЕЗ обратной отправки (защита от перезаписи дефолтом).
        const patch: Partial<MusicState> = {};
        if (typeof s.music_volume === "number" && Number.isFinite(s.music_volume)) {
          const vol = Math.max(0, Math.min(1, s.music_volume));
          engine.setVolume(vol);
          patch.volume = vol;
        }
        if (typeof s.music_muted === "boolean") {
          engine.setMuted(s.music_muted);
          patch.muted = s.music_muted;
        }
        if (typeof s.crossfade_s === "number" && Number.isFinite(s.crossfade_s)) {
          patch.crossfade = Math.max(0, Math.min(12, s.crossfade_s));
        }
        let nextQ = get().queue;
        let qChanged = false;
        if (typeof s.music_shuffle === "boolean" && s.music_shuffle !== nextQ.shuffle) {
          nextQ = Q.setShuffle(nextQ, s.music_shuffle);
          qChanged = true;
        }
        if (s.music_repeat && (s.music_repeat === "off" || s.music_repeat === "all" || s.music_repeat === "one") && s.music_repeat !== nextQ.repeat) {
          nextQ = { ...nextQ, repeat: s.music_repeat };
          qChanged = true;
        }
        if (qChanged) patch.queue = nextQ;
        if (Object.keys(patch).length > 0) set(patch);
      },

      async like() {
        const t = current();
        if (!t) return;
        if (t.source === "yandex") {
          await client.call("media_yandex", { op: "like", id: t.id, on: true });
          markLiked(t.id, true);
        }
        else await client.call("media_playlist", { op: "like", track_id: t.id });
      },
      async dislike() {
        const t = current();
        if (t?.source === "yandex") await client.call("media_yandex", { op: "like", id: t.id, on: false }).catch(() => {});
        await get().next();
      },

      async command(cmd, arg) {
        const s = get();
        switch (cmd) {
          case "toggle":
            if (s.queue.items.length === 0) return s.command("play_liked");
            return s.toggle();
          case "pause": if (s.status === "playing") return s.toggle(); return;
          case "play":
            if (s.queue.items.length === 0) return s.command("play_liked");
            if (s.status === "paused") return s.toggle();
            return;
          case "next": return s.next();
          case "prev": return s.prev();
          case "prevTrack": return s.prevTrack();
          case "seek": return s.seek(Number(arg) || 0);
          case "seekBy": return s.seekBy(Number(arg) || 0);
          case "shuffle": return s.toggleShuffle();
          case "repeat": return s.cycleRepeat();
          case "mute": return s.toggleMute();
          case "volumeBy": return s.volumeBy(Number(arg) || 0);
          case "volumeSet": {
            const vol = Math.max(0, Math.min(1, (Number(arg) || 0) / 100));
            engine.setVolume(vol);
            set({ volume: vol });
            scheduleVolumeSave(vol, true);
            return;
          }
          case "ym_play": {
            const a = arg as YandexPlay;
            const prevQueue = get().queue;
            const shuffle = typeof a.shuffle === "boolean" ? a.shuffle : prevQueue.shuffle;
            const hasExplicitStart = typeof a.start_index === "number" && Number.isFinite(a.start_index);
            const startAt = hasExplicitStart
              ? Math.max(0, Math.min(a.tracks.length - 1, Math.floor(a.start_index!)))
              : (shuffle && a.tracks.length > 0 ? Math.floor(Math.random() * a.tracks.length) : 0);
            set({ queue: Q.setItems({ ...prevQueue, shuffle }, a.tracks, startAt),
                  station: a.station ? { id: a.station, batchId: a.batch_id ?? null } : null });
            return start(get().queue.index);
          }
          case "ym_enqueue": {
            const a = arg as YandexEnqueue;
            return s.enqueue(a.tracks, !!a.next);
          }
          case "ym_show": return s.setYandexShow(arg as YandexShow);
          case "ym_liked": {
            const a = arg as { id: Track["id"]; on: boolean };
            return markLiked(a.id, a.on);
          }
          case "queue_clear":
            set({ queue: Q.clearUpcoming(get().queue), station: null });
            return engine.preload(null);
          case "queue_remove": return s.remove(Number(arg));
          case "like": return s.like();
          case "dislike": return s.dislike();
          case "play_liked": {
            const pls = await client.call<{ items: { id: number; name: string }[] }>("media_library", { view: "playlists" });
            const fav = pls.items.find((p) => p.name === "Любимое");
            if (fav) {
              const r = await client.call<{ items: LibraryTrack[] }>("media_playlist", { op: "tracks", id: fav.id });
              if (r.items.length) return s.playTracks(r.items.map(fromLibrary));
            }
            const ym = await client.call<{ items: Track[] }>("media_yandex", { op: "liked" }).catch(() => ({ items: [] }));
            if (ym.items.length) return s.playTracks(ym.items);
            set({ error: "«Любимое» пока пусто" });
            return;
          }
          case "wave": return s.playStation(WAVE);
        }
      },
    };
  });

  // Ядру нужна очередь, чтобы Сакура могла ответить, что играет дальше и убрать трек по названию.
  // При смене только индекса (переключение трека) не пересылаем тысячи элементов повторно.
  store.subscribe((s, prev) => {
    const itemsChanged = s.queue.items !== prev.queue.items;
    const indexChanged = s.queue.index !== prev.queue.index;
    if (!itemsChanged && !indexChanged) return;
    if (itemsChanged) {
      void client.call("media_queue", {
        index: s.queue.index,
        items: s.queue.items.map((t) => ({ title: t.title, artist: t.artist })),
      }).catch(() => {});
    } else {
      void client.call("media_queue", { index: s.queue.index }).catch(() => {});
    }
  });
  return store;
}

export type MusicStore = ReturnType<typeof createMusicStore>;
