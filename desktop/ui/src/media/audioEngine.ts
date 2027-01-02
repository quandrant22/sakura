// Единый звуковой движок музыкального плеера (синглтон главного окна):
// два <audio> (текущий + предзагрузка следующего), Web Audio API:
//   MediaElementSource(el, el.volume=1.0) → crossfade Gain → master Gain (кривая v^1.5) → duck Gain → Analyser → destination
// Громкость применяется РОВНО В ОДНОМ МЕСТЕ (master.gain), el.volume всегда 1.0 (исключено двойное ослабление v²).
export interface AudioEngine {
  load(src: string, startAt?: number): Promise<void>;
  preload(src: string | null): void;
  /** Плавно перейти на src за seconds (0 — сразу, без паузы, если src предзагружен). */
  switchTo(src: string, seconds: number): Promise<void>;
  play(): Promise<void>;
  pause(): void;
  stop?(): void;
  seek(time: number): void;
  setVolume(v: number): void;
  setMuted(m: boolean): void;
  setDuck(gain: number, rampMs: number): void;
  setSinkId(id: string): Promise<void>;
  onTime(cb: (position: number, duration: number) => void): void;
  onEnded(cb: () => void): void;
  onError(cb: (message: string) => void): void;
  onLevel(cb: (bars: number[]) => void): void;
}

const BARS = 8;
export const DEFAULT_ENGINE_VOLUME = 0.5;
const DUCK_WATCHDOG_MS = 65_000;

/** Перцептивная кривая громкости: 0 -> 0, 0.5 -> ~0.354 (-9 дБ), 1.0 -> 1.0 (0 дБ, полная громкость). */
export function volumeToGain(v: number): number {
  const clamped = Math.max(0, Math.min(1, Number.isFinite(v) ? v : DEFAULT_ENGINE_VOLUME));
  if (clamped <= 0) return 0;
  if (clamped >= 1) return 1;
  return Math.pow(clamped, 1.5);
}

type SinkCtx = AudioContext & { setSinkId?: (id: string) => Promise<void> };

export class HtmlAudioEngine implements AudioEngine {
  private els: [HTMLAudioElement, HTMLAudioElement];
  private gains: GainNode[] = [];
  private active = 0;
  private ctx: SinkCtx | null = null;
  private master: GainNode | null = null;
  private duck: GainNode | null = null;
  private analyser: AnalyserNode | null = null;
  private volume = DEFAULT_ENGINE_VOLUME;
  private muted = false;
  private duckTarget = 1.0;
  private duckWatchdog: ReturnType<typeof setTimeout> | null = null;
  private crossfadeTimer: ReturnType<typeof setTimeout> | null = null;
  private timeCb: (p: number, d: number) => void = () => {};
  private endedCb: () => void = () => {};
  private errorCb: (m: string) => void = () => {};
  private levelCb: (b: number[]) => void = () => {};
  private raf = 0;
  private lastLevel = 0;
  private disposed = false;

  constructor() {
    const mk = () => {
      const a = new Audio();
      a.crossOrigin = "anonymous"; // иначе Web Audio отдаст тишину для http://127.0.0.1
      a.preload = "auto";
      a.volume = 1.0;
      a.muted = false;
      return a;
    };
    this.els = [mk(), mk()];
    this.els.forEach((el, i) => {
      el.addEventListener("timeupdate", () => i === this.active && this.timeCb(el.currentTime, el.duration || 0));
      el.addEventListener("ended", () => i === this.active && this.endedCb());
      el.addEventListener("error", () => i === this.active && el.src && this.errorCb(this.describe(el)));
    });
  }

  private describe(el: HTMLAudioElement): string {
    const c = el.error?.code;
    return c === 4 ? "Формат не поддерживается" : c === 2 ? "Ошибка сети" : "Не удалось воспроизвести";
  }

  /** Граф Web Audio создаётся лениво. Всегда фиксируем el.volume = 1.0 (громкость только в master.gain!). */
  private graph() {
    if (this.ctx) return;
    const ctx: SinkCtx = new AudioContext();
    this.ctx = ctx;
    this.duck = ctx.createGain();
    this.duck.gain.value = this.duckTarget;
    this.master = ctx.createGain();
    this.analyser = ctx.createAnalyser();
    this.analyser.fftSize = 256;
    this.els.forEach((el) => {
      // КРИТИЧНО: сбрасываем el.volume = 1.0 до подключения MediaElementSource,
      // чтобы исключить двойное умножение el.volume * master.gain (v²)!
      el.volume = 1.0;
      el.muted = false;
      const g = ctx.createGain();
      ctx.createMediaElementSource(el).connect(g);
      g.connect(this.master!);
      this.gains.push(g);
    });
    this.gains[this.active]!.gain.value = 1;
    this.gains[1 - this.active]!.gain.value = 0; // второй плеер молчит до перехода
    this.master.connect(this.duck);
    this.duck.connect(this.analyser);
    this.analyser.connect(ctx.destination);
    this.applyVolume();
    this.loopLevel();
  }

  private loopLevel = () => {
    if (this.disposed) return;
    this.raf = requestAnimationFrame(this.loopLevel);
    const now = performance.now();
    if (!this.analyser || now - this.lastLevel < 100) return; // 10 раз в секунду
    this.lastLevel = now;
    const data = new Uint8Array(this.analyser.frequencyBinCount);
    this.analyser.getByteFrequencyData(data);
    const per = Math.floor(data.length / BARS);
    const bars = Array.from({ length: BARS }, (_, b) => {
      let s = 0;
      for (let i = b * per; i < (b + 1) * per; i++) s += data[i]!;
      return Math.round((s / per / 255) * 1000) / 1000;
    });
    this.levelCb(bars);
  };

  private applyVolume() {
    const gain = this.muted ? 0 : volumeToGain(this.volume);
    if (this.master && this.ctx) {
      // Гарантируем el.volume = 1.0, громкость управляется исключительно через master.gain.
      for (const el of this.els) {
        if (el.volume !== 1.0) el.volume = 1.0;
        if (el.muted) el.muted = false;
      }
      this.master.gain.setValueAtTime(gain, this.ctx.currentTime);
    } else {
      // До инициализации AudioContext (до первого play) держим откалиброванную громкость на <audio>.
      this.els.forEach((el) => {
        el.volume = gain;
        el.muted = this.muted;
      });
    }
  }

  private clearCrossfadeTimer() {
    if (this.crossfadeTimer) {
      clearTimeout(this.crossfadeTimer);
      this.crossfadeTimer = null;
    }
  }

  private elAt(i: number): HTMLAudioElement {
    return i === 0 ? this.els[0] : this.els[1];
  }

  private get el(): HTMLAudioElement {
    return this.elAt(this.active);
  }

  /** Жёсткая остановка неактивного <audio>, чтобы два трека физически не могли играть поверх друг друга. */
  private silenceOther() {
    this.clearCrossfadeTimer();
    const otherIdx = 1 - this.active;
    const other = this.elAt(otherIdx);
    other.pause();
    if (this.ctx && this.gains[otherIdx]) {
      const t = this.ctx.currentTime;
      this.gains[otherIdx]!.gain.cancelScheduledValues(t);
      this.gains[otherIdx]!.gain.setValueAtTime(0, t);
    }
    if (this.ctx && this.gains[this.active]) {
      const t = this.ctx.currentTime;
      this.gains[this.active]!.gain.cancelScheduledValues(t);
      this.gains[this.active]!.gain.setValueAtTime(1, t);
    }
  }

  async load(src: string, startAt = 0) {
    this.graph();
    if (this.ctx && this.ctx.state === "suspended") {
      await this.ctx.resume();
    }
    this.silenceOther();
    const el = this.el;
    el.pause();
    el.src = src;
    el.currentTime = startAt;
    await el.play();
  }

  preload(src: string | null) {
    const other = this.elAt(1 - this.active);
    if (!src) {
      other.pause();
      if (other.getAttribute("src")) {
        other.removeAttribute("src");
        other.load();
      }
      return;
    }
    if (other.src !== src) {
      other.pause();
      other.src = src;
      other.load();
    }
  }

  async switchTo(src: string, seconds: number) {
    this.graph();
    if (this.ctx && this.ctx.state === "suspended") {
      await this.ctx.resume();
    }
    this.clearCrossfadeTimer();
    const from = this.active;
    const to = 1 - from;
    const next = this.elAt(to);
    if (next.src !== src) next.src = src;
    next.currentTime = 0;
    this.active = to;
    const ctx = this.ctx!;
    const t = ctx.currentTime;
    const gFrom = this.gains[from]!.gain;
    const gTo = this.gains[to]!.gain;
    gTo.cancelScheduledValues(t);
    gFrom.cancelScheduledValues(t);
    if (seconds > 0) {
      gTo.setValueAtTime(0, t);
      gTo.linearRampToValueAtTime(1, t + seconds);
      gFrom.setValueAtTime(gFrom.value, t);
      gFrom.linearRampToValueAtTime(0, t + seconds);
      this.crossfadeTimer = setTimeout(() => {
        this.elAt(from).pause();
        this.crossfadeTimer = null;
      }, seconds * 1000 + 50);
    } else {
      gTo.setValueAtTime(1, t);
      gFrom.setValueAtTime(0, t);
      this.elAt(from).pause();
    }
    await next.play();
  }

  async play() {
    this.graph();
    if (this.ctx && this.ctx.state === "suspended") {
      await this.ctx.resume();
    }
    await this.el.play();
  }

  pause() {
    this.clearCrossfadeTimer();
    this.els.forEach((el) => el.pause());
  }

  stop() {
    this.clearCrossfadeTimer();
    this.els.forEach((el) => {
      el.pause();
      el.removeAttribute("src");
      el.load();
    });
  }

  seek(time: number) {
    const el = this.el;
    const maxT = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : time;
    el.currentTime = Math.max(0, Math.min(time, maxT));
  }

  setVolume(v: number) {
    this.volume = Math.max(0, Math.min(1, Number.isFinite(v) ? v : DEFAULT_ENGINE_VOLUME));
    this.applyVolume();
  }

  setMuted(m: boolean) {
    this.muted = Boolean(m);
    this.applyVolume();
  }

  setDuck(gain: number, rampMs: number) {
    const target = Math.max(0.05, Math.min(1.0, Number.isFinite(gain) ? gain : 1.0));
    this.duckTarget = target;
    if (this.duckWatchdog) {
      clearTimeout(this.duckWatchdog);
      this.duckWatchdog = null;
    }
    // Сторожевой таймер: если duck < 1.0 не был снят за DUCK_WATCHDOG_MS (обрыв WS и т.п.),
    // гарантированно восстанавливаем 100% пользовательской громкости.
    if (target < 0.99) {
      this.duckWatchdog = setTimeout(() => {
        this.duckWatchdog = null;
        this.setDuck(1.0, 600);
      }, DUCK_WATCHDOG_MS);
    }
    if (!this.ctx || !this.duck) return;
    const t = this.ctx.currentTime;
    this.duck.gain.cancelScheduledValues(t);
    this.duck.gain.setValueAtTime(this.duck.gain.value, t);
    this.duck.gain.linearRampToValueAtTime(target, t + Math.max(0, rampMs) / 1000);
  }

  async setSinkId(id: string) {
    this.graph();
    // Звук идёт через Web Audio — устройство выбирается у AudioContext (Chromium 110+).
    if (this.ctx?.setSinkId) await this.ctx.setSinkId(id === "default" ? "" : id);
  }

  onTime(cb: (p: number, d: number) => void) { this.timeCb = cb; }
  onEnded(cb: () => void) { this.endedCb = cb; }
  onError(cb: (m: string) => void) { this.errorCb = cb; }
  onLevel(cb: (b: number[]) => void) { this.levelCb = cb; }

  /** Для диагностики и unit-тестов. */
  debugState() {
    return {
      volume: this.volume,
      muted: this.muted,
      duckTarget: this.duckTarget,
      masterGain: this.master?.gain.value ?? null,
      duckGain: this.duck?.gain.value ?? null,
      elVolumes: [this.els[0].volume, this.els[1].volume] as [number, number],
      active: this.active,
    };
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    this.clearCrossfadeTimer();
    if (this.duckWatchdog) {
      clearTimeout(this.duckWatchdog);
      this.duckWatchdog = null;
    }
    this.els.forEach((el) => {
      el.pause();
      el.removeAttribute("src");
    });
    void this.ctx?.close();
    this.ctx = null;
    this.master = null;
    this.duck = null;
    this.analyser = null;
    this.gains = [];
  }
}

declare global {
  interface Window {
    __sakuraAudioEngine?: HtmlAudioEngine;
  }
}

/**
 * Строгий синглтон аудио-движка на всё окно Electron (переживает React StrictMode и HMR без дублей).
 * При создании нового экземпляра предыдущий гарантированно уничтожается (dispose).
 */
export function acquireSingletonAudioEngine(forceRecreate = false): HtmlAudioEngine {
  if (typeof window === "undefined") {
    return new HtmlAudioEngine();
  }
  if (forceRecreate && window.__sakuraAudioEngine) {
    window.__sakuraAudioEngine.dispose();
    delete window.__sakuraAudioEngine;
  }
  if (!window.__sakuraAudioEngine) {
    window.__sakuraAudioEngine = new HtmlAudioEngine();
  }
  return window.__sakuraAudioEngine;
}

export function disposeSingletonAudioEngine(): void {
  if (typeof window !== "undefined" && window.__sakuraAudioEngine) {
    window.__sakuraAudioEngine.dispose();
    delete window.__sakuraAudioEngine;
  }
}
