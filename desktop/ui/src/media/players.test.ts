import { describe, expect, test, vi } from "vitest";

import type { CoreClient } from "../api/client";
import { CoreError } from "../api/types";
import { type AudioEngine, HtmlAudioEngine, volumeToGain } from "./audioEngine";
import { createMusicStore } from "./musicStore";
import type { Track } from "./types";
import { createVideoStore, openLocalVideo } from "./videoStore";

class FakeEngine implements AudioEngine {
  log: string[] = [];
  time: (p: number, d: number) => void = () => {};
  ended: () => void = () => {};
  err: (m: string) => void = () => {};
  failOnLoad: ((src: string) => Error | null) | null = null;
  async load(src: string) {
    this.log.push(`load ${src}`);
    const e = this.failOnLoad?.(src);
    if (e) throw e;
  }
  preload(src: string | null) { this.log.push(`preload ${src}`); }
  async switchTo(src: string, s: number) {
    this.log.push(`switch ${src} ${s}`);
    const e = this.failOnLoad?.(src);
    if (e) throw e;
  }
  async play() { this.log.push("play"); }
  pause() { this.log.push("pause"); }
  seek(t: number) { this.log.push(`seek ${t}`); }
  setVolume(v: number) { this.log.push(`vol ${v.toFixed(2)}`); }
  setMuted(m: boolean) { this.log.push(`mute ${m}`); }
  setDuck() {}
  async setSinkId(id: string) { this.log.push(`sink ${id}`); }
  onTime(cb: (p: number, d: number) => void) { this.time = cb; }
  onEnded(cb: () => void) { this.ended = cb; }
  onError(cb: (m: string) => void) { this.err = cb; }
  onLevel() {}
}

class FakeCore implements CoreClient {
  calls: { type: string; payload: Record<string, unknown> }[] = [];
  handlers: Record<string, (p: Record<string, unknown>) => unknown> = {
    media_urls: (p) => ({ src: `http://m/${p.track_id}`, cover: null, subtitles: [], position: 12, siblings: [7, 8, 9] }),
  };
  async call<T>(type: string, payload: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ type, payload });
    const h = this.handlers[type];
    return (h ? h(payload) : undefined) as T;
  }
  server<T>(): Promise<T> { return Promise.reject(new Error("no")); }
  onEvent() { return () => {}; }
  onLink() { return () => {}; }
  start() {}
  stop() {}
  states() { return this.calls.filter((c) => c.type === "media_state").map((c) => c.payload); }
}

const tr = (id: number): Track => ({ id, source: "local", title: `T${id}`, artist: "A", album: "LP", duration: 100 });

describe("музыкальный плеер", () => {
  test("играть список: загрузка, предзагрузка следующего, отчёт ядру", async () => {
    const core = new FakeCore();
    const eng = new FakeEngine();
    const m = createMusicStore(core, eng);
    await m.getState().playTracks([tr(1), tr(2), tr(3)], 0);
    await vi.waitFor(() => expect(eng.log).toContain("preload http://m/2"));
    // Громкость применяется к аудио-бэкенду ДО загрузки и старта первого трека (без хлопка на 100%)
    const volIdx = eng.log.indexOf("vol 0.50");
    const loadIdx = eng.log.indexOf("load http://m/1");
    expect(volIdx).toBeGreaterThanOrEqual(0);
    expect(loadIdx).toBeGreaterThan(volIdx);
    expect(m.getState().status).toBe("playing");
    expect(core.states()[0]).toMatchObject({ player: "music", status: "playing", title: "T1", track_id: 1, new_track: true });
  });

  test("следующий без паузы, конец очереди, повтор одного", async () => {
    const core = new FakeCore();
    const eng = new FakeEngine();
    const m = createMusicStore(core, eng);
    await m.getState().playTracks([tr(1), tr(2)], 0);
    eng.ended();
    await vi.waitFor(() => expect(eng.log).toContain("switch http://m/2 0"));
    expect(m.getState().current()?.id).toBe(2);
    eng.ended();
    await vi.waitFor(() => expect(m.getState().status).toBe("stopped"));
    m.getState().cycleRepeat();
    m.getState().cycleRepeat(); // one
    await m.getState().playAt(1);
    eng.ended();
    await vi.waitFor(() => expect(eng.log.slice(-2)).toEqual(["seek 0", "play"]));
  });

  test("п. 7: prev — в начало после 3 с, prevTrack — всегда предыдущий, команды prevTrack/seek", async () => {
    const eng = new FakeEngine();
    const m = createMusicStore(new FakeCore(), eng);
    await m.getState().playTracks([tr(1), tr(2), tr(3)], 1);
    eng.time(10, 100);
    await m.getState().prev();
    expect(m.getState().current()?.id).toBe(2);           // 10 с — перемотка в начало
    expect(eng.log.at(-1)).toBe("seek 0");
    eng.time(1, 100);
    await m.getState().prev();
    expect(m.getState().current()?.id).toBe(1);           // 1 с — предыдущий
    await m.getState().playAt(2);
    eng.time(50, 100);
    await m.getState().command("prevTrack");
    expect(m.getState().current()?.id).toBe(2);           // голосом «предыдущий трек» — сразу предыдущий
    eng.time(40, 100);
    await m.getState().command("seek", 0);                 // «трек сначала»
    expect(m.getState().current()?.id).toBe(2);
    expect(eng.log.at(-1)).toBe("seek 0");
  });

  test("плавный переход стартует за crossfade секунд до конца", async () => {
    const core = new FakeCore();
    const eng = new FakeEngine();
    const m = createMusicStore(core, eng);
    m.getState().setCrossfade(3);
    await m.getState().playTracks([tr(1), tr(2)], 0);
    eng.time(96, 100);
    expect(m.getState().current()?.id).toBe(1);
    eng.time(97.5, 100);
    await vi.waitFor(() => expect(eng.log).toContain("switch http://m/2 3"));
    eng.ended(); // конец старого трека не переключает ещё раз
    expect(m.getState().current()?.id).toBe(2);
  });

  test("голосовые команды", async () => {
    const core = new FakeCore();
    const eng = new FakeEngine();
    const m = createMusicStore(core, eng);
    await m.getState().playTracks([tr(1), tr(2), tr(3)], 0);
    const c = m.getState().command;
    await c("toggle");
    expect(m.getState().status).toBe("paused");
    await c("toggle");
    expect(m.getState().status).toBe("playing");
    m.setState({ position: 50 });
    await c("seekBy", 10);
    expect(eng.log).toContain("seek 60");
    await c("volumeBy", -30);
    expect(m.getState().volume).toBeCloseTo(0.20);
    expect(core.calls.some((x) => x.type === "media_settings" && x.payload.key === "music_volume")).toBe(true);
    await c("mute");
    expect(m.getState().muted).toBe(true);
    await c("shuffle");
    expect(m.getState().queue.shuffle).toBe(true);
    await c("repeat");
    expect(m.getState().queue.repeat).toBe("all");
    await c("like");
    expect(core.calls.some((x) => x.type === "media_playlist" && x.payload.op === "like")).toBe(true);
    await c("next");
    expect(m.getState().current()?.id).not.toBe(1);
  });

  test("Яндекс недоступен — понятная ошибка", async () => {
    const core = new FakeCore();
    core.handlers.media_yandex = () => { throw new CoreError("yandex_unavailable", "Яндекс.Музыка: не удалось (ссылка на трек)"); };
    const m = createMusicStore(core, new FakeEngine());
    await m.getState().playTracks([{ ...tr(1), id: "ym:1", source: "yandex" }]);
    expect(m.getState().status).toBe("stopped");
    expect(m.getState().error).toContain("Используйте внешний плеер");
  });

  describe("Яндекс.Музыка", () => {
    const ym = (id: number): Track => ({ id: `ym:${id}`, source: "yandex", title: `Y${id}`, artist: "A", album: "", duration: 100 });
    const setup = () => {
      const core = new FakeCore();
      core.handlers.media_yandex = (p) => {
        if (p.op === "stream") return { src: `http://y/${p.id}` };
        if (p.op === "station") return { items: [ym(10), ym(11)], batch_id: "b2" };
        return { ok: true };
      };
      const eng = new FakeEngine();
      return { core, eng, m: createMusicStore(core, eng) };
    };
    const ops = (core: FakeCore, op: string) => core.calls.filter((c) => c.type === "media_yandex" && c.payload.op === op);

    test("станция подгружает следующую порцию сама и не повторяет треки", async () => {
      const { core, m } = setup();
      await m.getState().command("ym_play", { tracks: [ym(1)], station: "track:1", batch_id: "b1" });
      await vi.waitFor(() => expect(m.getState().queue.items.map((t) => t.id)).toEqual(["ym:1", "ym:10", "ym:11"]));
      expect(ops(core, "station")[0]!.payload).toMatchObject({ station: "track:1", after: "ym:1" });
      expect(m.getState().station).toEqual({ id: "track:1", batchId: "b2" });
    });

    test("отзывы станции: начало, пропуск, дослушал до конца", async () => {
      const { core, eng, m } = setup();
      await m.getState().command("ym_play", { tracks: [ym(1), ym(2), ym(3), ym(4), ym(5)], station: "user:onyourwave" });
      await m.getState().next();
      eng.ended();
      await vi.waitFor(() => expect(m.getState().current()?.id).toBe("ym:3"));
      expect(ops(core, "feedback").map((c) => c.payload.event)).toEqual(
        expect.arrayContaining(["trackStarted", "skip", "trackFinished"]));
    });

    test("обычный список выключает станцию", async () => {
      const { m } = setup();
      await m.getState().command("ym_play", { tracks: [ym(1)], station: "track:1" });
      await m.getState().playTracks([tr(1)]);
      expect(m.getState().station).toBeNull();
    });

    test("в очередь: в конец, следующим, а в пустую — сразу играть", async () => {
      const { m } = setup();
      await m.getState().command("ym_enqueue", { tracks: [ym(1)] });
      expect(m.getState().status).toBe("playing");
      await m.getState().command("ym_enqueue", { tracks: [ym(2)] });
      await m.getState().command("ym_enqueue", { tracks: [ym(3), ym(4)], next: true });
      expect(m.getState().queue.items.map((t) => t.id)).toEqual(["ym:1", "ym:3", "ym:4", "ym:2"]);
    });

    test("ядро знает очередь и текущий трек Яндекса", async () => {
      const { core, m } = setup();
      await m.getState().command("ym_play", { tracks: [ym(1), ym(2), ym(3), ym(4)] });
      expect(core.states().at(-1)).toMatchObject({ ym_id: "ym:1", track_id: null });
      const sent = core.calls.filter((c) => c.type === "media_queue").at(-1)!.payload;
      expect(sent).toMatchObject({ index: 0 });
      expect((sent.items as unknown[]).length).toBe(4);
    });

    test("лайк: состояние с сервера, переключение и откат при ошибке", async () => {
      const { core, m } = setup();
      const base = core.handlers.media_yandex!;
      core.handlers.media_yandex = (p) => (p.op === "likes" ? { ids: ["ym:1"] } : base(p));
      await m.getState().command("ym_play", { tracks: [ym(1), ym(2)] });
      await vi.waitFor(() => expect(m.getState().likedIds.has("ym:1")).toBe(true));
      await m.getState().toggleLike();
      expect(m.getState().likedIds.has("ym:1")).toBe(false);
      expect(ops(core, "unlike")).toHaveLength(1);
      core.handlers.media_yandex = () => { throw new Error("нет сети"); };
      await m.getState().toggleLike();
      expect(m.getState().likedIds.has("ym:1")).toBe(false);
      expect(m.getState().error).toBe("нет сети");
    });

    test("текст песни открывается на экране, без текста — понятная ошибка", async () => {
      const { core, m } = setup();
      await m.getState().command("ym_play", { tracks: [ym(1)] });
      core.handlers.media_yandex = (p) => (p.op === "lyrics_synced"
        ? { synced: false, lines: [], text: "строка" } : { ok: true });
      await m.getState().showLyrics();
      expect(ops(core, "lyrics_synced").map((c) => c.payload.id)).toEqual(["ym:1"]);
      expect(m.getState().yandexShow).toEqual({
        view: "lyrics", title: "Y1 — A", text: "строка", synced: false, lines: [],
      });
      m.getState().setYandexShow(null);
      core.handlers.media_yandex = () => ({ synced: false, lines: [], text: null });
      await m.getState().showLyrics();
      expect(m.getState().yandexShow).toBeNull();
      expect(m.getState().error).toBe("У этой песни нет текста");
    });

    test("караоке сохраняет время строк и собирает текст при отсутствии отдельного поля", async () => {
      const { core, m } = setup();
      await m.getState().command("ym_play", { tracks: [ym(1)] });
      const lines = [{ time: 0, text: "Куплет" }, { time: 12.5, text: "Припев" }];
      core.handlers.media_yandex = () => ({ synced: true, lines });
      await m.getState().showLyrics();
      expect(m.getState().yandexShow).toEqual({
        view: "lyrics", title: "Y1 — A", text: "Куплет\nПрипев", synced: true, lines,
      });
    });

    test("станция при перемешивании считает оставшиеся треки по порядку игры", async () => {
      const { core, m } = setup();
      await m.getState().command("ym_play", { tracks: [ym(1), ym(2), ym(3), ym(4), ym(5), ym(6)], station: "s" });
      await vi.waitFor(() => expect(core.states().length).toBeGreaterThan(0));
      const before = ops(core, "station").length;
      m.setState({ queue: { ...m.getState().queue, shuffle: true, index: 5, order: [5, 0, 1, 2, 3, 4] } });
      await m.getState().playAt(5);
      expect(ops(core, "station").length).toBe(before);
    });

    test("очистить очередь, убрать трек, точная громкость", async () => {
      const { m } = setup();
      await m.getState().command("ym_play", { tracks: [ym(1), ym(2), ym(3)] });
      await m.getState().command("queue_remove", 2);
      expect(m.getState().queue.items.map((t) => t.id)).toEqual(["ym:1", "ym:2"]);
      await m.getState().command("queue_clear");
      expect(m.getState().queue.items.map((t) => t.id)).toEqual(["ym:1"]);
      await m.getState().command("volumeSet", 40);
      expect(m.getState().volume).toBeCloseTo(0.4);
    });
  });

  test("перетаскивание в очереди и «играть следующим»", async () => {
    const m = createMusicStore(new FakeCore(), new FakeEngine());
    await m.getState().playTracks([tr(1), tr(2), tr(3)], 0);
    m.getState().move(2, 0);
    expect(m.getState().queue.items.map((t) => t.id)).toEqual([3, 1, 2]);
    expect(m.getState().current()?.id).toBe(1);
    m.getState().playNext(tr(9));
    expect(m.getState().queue.items.map((t) => t.id)).toEqual([3, 1, 9, 2]);
  });
});

describe("видеоплеер", () => {
  const ctl = () => {
    const log: string[] = [];
    return { log, c: {
      toggle: () => log.push("toggle"), pause: () => log.push("pause"), seekBy: (d: number) => log.push(`seek ${d}`),
      setRate: (r: number) => log.push(`rate ${r}`), fullscreen: () => log.push("fs"),
      setSubtitle: (i: number) => log.push(`sub ${i}`), currentTime: () => 0,
    } };
  };

  test("локальное видео: позиция, субтитры, соседи, команды", async () => {
    const core = new FakeCore();
    core.handlers.media_urls = (p) => ({ src: `http://v/${p.track_id}`, position: 12, siblings: [7, 8, 9],
      subtitles: [{ index: 0, label: "a.ru.vtt", src: "s0" }, { index: 1, label: "a.en.srt", src: "s1" }] });
    const v = createVideoStore(core);
    const { log, c } = ctl();
    v.getState().attach(c);
    await openLocalVideo(core, v, 8, "Фильм");
    expect(v.getState().source).toMatchObject({ kind: "local", trackId: 8, start: 12 });
    expect(v.getState().subtitle).toBe(0);
    await v.getState().command("subtitles");
    await v.getState().command("subtitles");
    expect(v.getState().subtitle).toBe(-1);
    await v.getState().command("rateBy", 0.25);
    await v.getState().command("rateBy", 5);
    expect(v.getState().rate).toBe(2);
    await v.getState().command("seekBy", -10);
    await v.getState().command("toggle");
    await v.getState().command("theater");
    expect(v.getState().theater).toBe(true);
    expect(log).toEqual(["sub 1", "sub -1", "rate 1.25", "rate 2", "seek -10", "toggle"]);
    await v.getState().command("next");
    expect(v.getState().source).toMatchObject({ trackId: 9 });
  });

  test("ошибки YouTube 101/150 — встраивание запрещено", () => {
    const v = createVideoStore(new FakeCore());
    v.getState().open({ kind: "youtube", videoId: "dQw4w9WgXcQ", playerUrl: "http://127.0.0.1/p", title: "", start: 0 });
    v.getState().onYoutubeError(150);
    expect(v.getState().embedBlocked).toBe(true);
    expect(v.getState().error).toBe("Автор запретил встраивание этого видео");
    v.getState().onYoutubeError(5);
    expect(v.getState().embedBlocked).toBe(false);
  });

  test("отчёт ядру при смене статуса", () => {
    const core = new FakeCore();
    const v = createVideoStore(core);
    v.getState().open({ kind: "youtube", videoId: "dQw4w9WgXcQ", playerUrl: "p", title: "Клип", start: 0 });
    v.getState().onPlayer({ status: "playing", position: 3, duration: 200 });
    expect(core.states().at(-1)).toMatchObject({ player: "video", status: "playing", source: "youtube", title: "Клип" });
  });
});

describe("единый плеер: голос -> UI без дублей", () => {
  test("ym_play из голоса управляется паузой, next и громкостью из UI без второго плеера", async () => {
    const core = new FakeCore();
    const eng = new FakeEngine();
    core.handlers.media_yandex = (p) => {
      if (p.op === "stream") return { src: `http://y/${p.id}` };
      if (p.op === "likes") return { ids: ["ym:10", "ym:20"] };
      return { ok: true };
    };
    const m = createMusicStore(core, eng);

    // 1) Приходит голосовая команда ym_play (очередь «Мне нравится»)
    await m.getState().command("ym_play", {
      tracks: [
        { id: "ym:10", source: "yandex", title: "JDM бабуля", artist: "Svyatosha", album: "", duration: 180 },
        { id: "ym:20", source: "yandex", title: "Next Song", artist: "Artist", album: "", duration: 200 },
      ],
      shuffle: false,
    });
    expect(m.getState().status).toBe("playing");
    expect(m.getState().current()?.title).toBe("JDM бабуля");
    expect(eng.log).toContain("load http://y/ym:10");

    // 2) UI жмёт Паузу -> паузит тот же движок
    await m.getState().toggle();
    expect(m.getState().status).toBe("paused");
    expect(eng.log.at(-1)).toBe("pause");

    // 3) UI меняет громкость -> применяется к тому же движку
    m.getState().setVolume(0.52);
    expect(m.getState().volume).toBeCloseTo(0.52);
    expect(eng.log.at(-1)).toBe("vol 0.52");

    // 4) UI жмёт Next -> переключает тот же движок на следующий трек очереди
    await m.getState().next();
    expect(m.getState().current()?.id).toBe("ym:20");
    expect(m.getState().status).toBe("playing");
    expect(eng.log.some((x) => x.includes("http://y/ym:20"))).toBe(true);
  });

  test("ended -> Just-in-Time pre-fetch за 18с и бесшовный переход по очереди 2041 трека", async () => {
    const core = new FakeCore();
    const eng = new FakeEngine();
    const streamCalls: Record<string, unknown>[] = [];
    core.handlers.media_yandex = (p) => {
      if (p.op === "stream") {
        streamCalls.push(p);
        return { src: `http://y/${p.id}?v=${streamCalls.length}` };
      }
      if (p.op === "likes") return { ids: [] };
      return { ok: true };
    };
    const m = createMusicStore(core, eng);
    const liked: Track[] = Array.from({ length: 2041 }, (_, i) => ({
      id: `ym:${i}`,
      source: "yandex",
      title: i === 777 ? "JDM бабуля" : `Track ${i}`,
      artist: "Artist",
      album: "",
      duration: 180,
    }));

    // Голосовой запуск конкретного трека с полным плейлистом «Мне нравится» и start_index=777
    await m.getState().command("ym_play", { tracks: liked, start_index: 777, shuffle: false });
    expect(m.getState().queue.items.length).toBe(2041);
    expect(m.getState().current()?.id).toBe("ym:777");
    // На 0-й секунде НЕТ раннего preload следующего Яндекс-трека (защита от протухания CDN-ссылки)
    expect(streamCalls.some((c) => c.id === "ym:778")).toBe(false);

    // За 15с до конца (165 / 180) срабатывает фоновый Just-in-Time pre-fetch для ym:778
    eng.time(165, 180);
    await vi.waitFor(() => expect(streamCalls.some((c) => c.id === "ym:778" && c.prefetch === true)).toBe(true));

    // Окончание трека (ended) -> плавно переходит к ym:778 со свежим запросом ссылки
    eng.ended();
    await vi.waitFor(() => expect(m.getState().current()?.id).toBe("ym:778"));
    expect(m.getState().status).toBe("playing");
  });

  test("ошибка потока 403 -> 1 ретрай с fresh=true, при повторе -> автопереход + стоп после 5 ошибок подряд", async () => {
    const core = new FakeCore();
    const eng = new FakeEngine();
    const streamCalls: Record<string, unknown>[] = [];
    core.handlers.media_yandex = (p) => {
      if (p.op === "stream") {
        streamCalls.push(p);
        return { src: `http://y/${p.id}${p.fresh ? "?fresh=1" : ""}` };
      }
      if (p.op === "likes") return { ids: [] };
      return { ok: true };
    };
    const m = createMusicStore(core, eng);
    const tracks: Track[] = [1, 2, 3, 4, 5, 6].map((i) => ({
      id: `ym:${i}`, source: "yandex", title: `T${i}`, artist: "A", album: "", duration: 100,
    }));

    // Кейс 1: первая загрузка ym:1 падает, но ретрай с fresh=1 успешен!
    eng.failOnLoad = (src) => (src === "http://y/ym:1" ? new Error("HTTP 403") : null);
    await m.getState().playTracks(tracks, 0);
    expect(streamCalls.some((c) => c.id === "ym:1" && c.fresh === true)).toBe(true);
    expect(m.getState().current()?.id).toBe("ym:1");
    expect(m.getState().status).toBe("playing");

    // Кейс 2: ym:2 падает даже после ретрая -> автоматически переходим к ym:3!
    eng.failOnLoad = (src) => (src.includes("ym:2") ? new Error("HTTP 410") : null);
    await m.getState().next();
    expect(m.getState().current()?.id).toBe("ym:3");
    expect(m.getState().status).toBe("playing");

    // Кейс 3: 5 треков подряд падают -> остановка без бесконечного цикла
    eng.failOnLoad = () => new Error("Network error");
    await m.getState().playTracks(tracks, 0);
    expect(m.getState().status).toBe("stopped");
    expect(m.getState().error).toContain("слишком много ошибок подряд");
  });

  test("кривая громкости v^1.5 и отсутствие двойного ослабления el.volume * master.gain", async () => {
    expect(volumeToGain(0)).toBe(0);
    expect(volumeToGain(0.5)).toBeCloseTo(Math.pow(0.5, 1.5), 4);
    expect(volumeToGain(1)).toBe(1);

    // Мокаем AudioContext и HTMLAudioElement.play в jsdom
    const fakeGain = () => ({
      gain: {
        value: 1,
        setValueAtTime(v: number) { this.value = v; },
        cancelScheduledValues() {},
        linearRampToValueAtTime(v: number) { this.value = v; },
      },
      connect() {},
    });
    const fakeCtx = {
      state: "suspended",
      currentTime: 0,
      destination: {},
      resume: vi.fn(async function (this: { state: string }) { this.state = "running"; }),
      close: vi.fn(async () => {}),
      createGain: vi.fn(fakeGain),
      createAnalyser: vi.fn(() => ({ fftSize: 256, frequencyBinCount: 128, connect() {}, getByteFrequencyData() {} })),
      createMediaElementSource: vi.fn(() => ({ connect() {} })),
    };
    const origAC = globalThis.AudioContext;
    const origPlay = HTMLMediaElement.prototype.play;
    const origPause = HTMLMediaElement.prototype.pause;
    const origLoad = HTMLMediaElement.prototype.load;
    // @ts-expect-error test mock
    globalThis.AudioContext = vi.fn(function () { return fakeCtx; });
    HTMLMediaElement.prototype.play = vi.fn(async () => {});
    HTMLMediaElement.prototype.pause = vi.fn(() => {});
    HTMLMediaElement.prototype.load = vi.fn(() => {});
    try {
      const eng = new HtmlAudioEngine();
      // Выставляем громкость ДО создания WebAudio-графа (как при старте приложения!)
      eng.setVolume(0.5);
      // После загрузки трека AudioContext должен быть resumed, el.volume ОБЯЗАН быть 1.0 (нет v²!),
      // а masterGain == volumeToGain(0.5)
      await eng.load("http://127.0.0.1/yandex/1");
      expect(fakeCtx.resume).toHaveBeenCalled();
      const dbg = eng.debugState();
      expect(dbg.elVolumes).toEqual([1, 1]);
      expect(dbg.masterGain).toBeCloseTo(volumeToGain(0.5), 4);

      // На 100% громкости masterGain строго 1.0 (0 dB), elVolumes строго [1, 1]
      eng.setVolume(1.0);
      expect(eng.debugState().masterGain).toBe(1);
      expect(eng.debugState().elVolumes).toEqual([1, 1]);
      eng.dispose();
    } finally {
      globalThis.AudioContext = origAC;
      HTMLMediaElement.prototype.play = origPlay;
      HTMLMediaElement.prototype.pause = origPause;
      HTMLMediaElement.prototype.load = origLoad;
    }
  });
});
