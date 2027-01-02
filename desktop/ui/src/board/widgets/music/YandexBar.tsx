// Панель Яндекс.Музыки (режим remote): пульт приложения через ядро (SMTC, громкость сессии),
// оформленный в единой системе Liquid Obsidian & Neural Sakura с динамическим свечением обложки,
// сакуровой аурой кнопки Play, живым эквалайзером и тонким светящимся прогресс-баром.
import {
  ExternalLink, Heart, HeartCrack, ListMusic, MoreHorizontal, Pause, Play, Repeat, Repeat1, Search, Settings2, Shuffle,
  SkipBack, SkipForward, Volume2, VolumeX, X,
} from "lucide-react";
import { type MouseEvent, type PointerEvent, type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { usePrefs } from "../../../layout/prefs";
import { useMediaClient } from "../../../media/MediaContext";
import {
  type ControlResult, dominantColor, extrapolate, fmt, type Hint, hintFor, prevAction, type QueueRow, type RemoteState,
  TOKEN_STEPS,
  visibleControls,
} from "./barLogic";

const POLL_MS = 2000;
const TICK_MS = 250;

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(690);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => setW(e?.contentRect.width ?? 690));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function useRemote() {
  const client = useMediaClient();
  const [st, setSt] = useState<RemoteState | null>(null);
  const [fetchedAt, setFetchedAt] = useState(0);
  const [now, setNow] = useState(0);

  const refresh = useCallback(async () => {
    try {
      const r = await client.call<RemoteState>("media_ymremote", { op: "state" });
      if (r) { setSt(r); setFetchedAt(performance.now()); }
    } catch {
      setSt((s) => s ?? { status: "no_smtc" });
    }
  }, [client]);

  useEffect(() => client.onEvent((ev) => {
    const e = ev as { type: string; state?: RemoteState & { seq: number }; seq?: number; cover?: string };
    if (e.type === "music_state" && e.state) {
      const next = e.state;
      setSt((prev) => {
        const sameTrack = prev && prev.title === next.title && prev.artist === next.artist && prev.album === next.album;
        return { ...(prev ?? {}), ...next, cover: sameTrack ? prev?.cover : null };
      });
      setFetchedAt(performance.now());
    } else if (e.type === "music_cover" && e.cover) {
      setSt((prev) => (prev && prev.seq === e.seq ? { ...prev, cover: e.cover } : prev));
    }
  }), [client]);
  const seq = st?.seq;
  useEffect(() => {
    if (seq != null) void client.call("music_ui_ack", { seq }).catch(() => {});
  }, [client, seq]);

  useEffect(() => {
    const first = setTimeout(() => void refresh(), 0);
    const poll = setInterval(() => { if (!document.hidden) void refresh(); }, POLL_MS);
    const tick = setInterval(() => { if (!document.hidden) setNow(performance.now()); }, TICK_MS);
    return () => { clearTimeout(first); clearInterval(poll); clearInterval(tick); };
  }, [refresh]);

  const position = extrapolate(st, fetchedAt ? Math.max(0, (now - fetchedAt) / 1000) : 0);
  return { st, position, refresh, client };
}

function useCoverColor(src: string | null | undefined) {
  const [color, setColor] = useState<string | null>(null);
  useEffect(() => {
    if (!src || typeof document === "undefined") return;
    const img = new Image();
    img.onload = () => {
      try {
        const c = document.createElement("canvas");
        c.width = c.height = 16;
        const ctx = c.getContext("2d");
        if (!ctx) return;
        ctx.drawImage(img, 0, 0, 16, 16);
        const rgb = dominantColor(ctx.getImageData(0, 0, 16, 16).data);
        setColor(rgb ? `rgb(${rgb.join(" ")})` : null);
      } catch {
        setColor(null);
      }
    };
    img.src = src;
  }, [src]);
  return src ? color : null;
}

function IconBtn(p: { label: string; title?: string; onClick?(e: MouseEvent): void; disabled?: boolean; active?: boolean;
                      dim?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={p.label}
      title={p.title ?? p.label}
      aria-pressed={p.active}
      disabled={p.disabled}
      onClick={p.onClick}
      className={
        "grid h-8 w-8 shrink-0 place-items-center rounded-full transition-all duration-200 hover:bg-white/[0.07] disabled:opacity-35 " +
        (p.dim ? "opacity-35 " : "") +
        (p.active ? "text-accent-light drop-shadow-[0_0_8px_rgba(255,100,164,0.65)]" : "text-ink-dim hover:text-ink")
      }
    >
      {p.children}
    </button>
  );
}

export function YandexBar({ onMenu }: { onMenu?(): void }) {
  const { st, position, refresh, client } = useRemote();
  const style = usePrefs((p) => p.musicBarStyle);
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hint, setHint] = useState<Hint | null>(null);
  const [help, setHelp] = useState(false);
  const [lyrics, setLyrics] = useState<string | null>(null);
  const [queue, setQueue] = useState<QueueRow[] | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [drag, setDrag] = useState<number | null>(null);
  const bg = useCoverColor(st?.cover);
  const show = visibleControls(width);
  const dur = st?.duration_s ?? 0;

  const control = async (op: string, value?: unknown, retried = false) => {
    try {
      const r = await client.call<ControlResult>("media_ymremote", { op, value });
      setHint(hintFor(r));
      if (r?.lyrics) setLyrics(r.lyrics);
      if (r?.queue) setQueue(r.queue);
      if (r && !r.ok && r.retry_ms && !retried) setTimeout(() => void control(op, value, true), r.retry_ms);
    } catch (e) {
      setHint({ text: String((e as Error).message || e), warn: true });
    }
    void refresh();
  };
  const restartWithButtons = async () => {
    setHint({ text: "Перезапускаю Яндекс.Музыку с поддержкой кнопок…", warn: false });
    try {
      const r = await client.call<ControlResult>("app_restart", { app: "yandex_music" });
      setHint(r.ok ? { text: r.detail, warn: false } : hintFor(r));
    } catch (e) {
      setHint({ text: String((e as Error).message || e), warn: true });
    }
    void refresh();
  };
  const needToken = (op: string) => (st?.can_like ? void control(op)
    : setHint({ text: st?.like_hint ?? "", warn: true, help: "token" }));

  const bubble = hint && (
    <div role="status" className={"liquid-glass absolute left-[94px] right-3 top-1.5 z-20 flex items-start gap-2 rounded-xl px-3 py-1.5 text-xs leading-snug shadow-soft " +
                                   (hint.warn ? "text-warn" : "text-ink")}>
      <span className="min-w-0 flex-1 whitespace-normal break-words">{hint.text}</span>
      {hint.help === "a11y" && (
        <button type="button" onClick={() => void restartWithButtons()}
                className="shrink-0 rounded-full border border-warn/50 px-2 py-0.5 text-[11px]">
          Перезапустить с поддержкой кнопок
        </button>
      )}
      {hint.help === "token" && (
        <button type="button" onClick={() => setHelp(true)} className="shrink-0 rounded-full border border-warn/50 px-2 py-0.5 text-[11px]">
          Как это сделать
        </button>
      )}
      <button type="button" aria-label="Скрыть подсказку" onClick={() => setHint(null)} className="shrink-0 text-ink-dim hover:text-ink">
        <X size={13} />
      </button>
    </div>
  );
  const popups = (
    <>
      {help && (
        <div role="dialog" aria-label="Как подключить Яндекс.Музыку"
             className="liquid-glass absolute inset-x-3 bottom-2 top-2 z-20 overflow-auto rounded-xl p-3 text-xs leading-relaxed text-ink shadow-soft">
          <div className="mb-1 flex items-center justify-between font-medium">Доступ к Яндекс.Музыке
            <button type="button" aria-label="Закрыть" onClick={() => setHelp(false)}><X size={14} /></button></div>
          <ol className="list-decimal pl-4">{TOKEN_STEPS.map((t) => <li key={t}>{t}</li>)}</ol>
        </div>
      )}
      {lyrics && (
        <div role="dialog" aria-label="Текст песни"
             className="liquid-glass absolute inset-x-3 bottom-2 top-2 z-20 flex flex-col rounded-xl p-3 text-xs leading-relaxed text-ink shadow-soft">
          <div className="mb-1.5 flex shrink-0 items-center justify-between font-medium">
            <span>Текст песни</span>
            <button type="button" aria-label="Закрыть текст" onClick={() => setLyrics(null)}><X size={14} /></button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto whitespace-pre-wrap pr-1">{lyrics}</div>
        </div>
      )}
      {queue && (
        <div role="dialog" aria-label="Очередь"
             className="liquid-glass absolute inset-x-3 bottom-2 top-2 z-20 flex flex-col rounded-xl p-3 text-xs text-ink shadow-soft">
          <div className="mb-1 flex shrink-0 items-center justify-between font-medium">
            <span>Очередь ({queue.length})</span>
            <button type="button" aria-label="Закрыть очередь" onClick={() => setQueue(null)}><X size={14} /></button>
          </div>
          <ol className="min-h-0 flex-1 space-y-0.5 overflow-y-auto overflow-x-hidden pr-1">{queue.map((q, i) => (
            <li key={i} aria-current={q.current || undefined}
                title={`${q.title} — ${q.artist}`}
                className={"flex min-w-0 items-center gap-2 rounded-lg px-2 py-1 " + (q.current ? "bg-accent/15 text-accent-light font-medium" : "")}>
              {q.current && (
                <span className="inline-flex h-2.5 items-end gap-[2px] shrink-0" aria-hidden>
                  <span className="eq-bar h-full w-[2px] rounded-full bg-accent-light" style={{ animationDelay: "0ms" }} />
                  <span className="eq-bar h-full w-[2px] rounded-full bg-cyan-neural" style={{ animationDelay: "160ms" }} />
                  <span className="eq-bar h-full w-[2px] rounded-full bg-purple-neural" style={{ animationDelay: "320ms" }} />
                </span>
              )}
              <span className="min-w-0 flex-1 truncate">{q.title} <span className="text-ink-dim">— {q.artist}</span></span>
            </li>))}</ol>
        </div>
      )}
      {searchOpen && (
        <div role="dialog" aria-label="Включить трек"
             className="liquid-glass absolute inset-x-3 bottom-2 top-2 z-20 flex flex-col justify-center rounded-xl p-3 text-xs shadow-soft">
          <div className="mb-2 flex items-center justify-between font-medium text-ink">
            <span>Включить трек в Яндекс.Музыке</span>
            <button type="button" aria-label="Закрыть поиск" onClick={() => setSearchOpen(false)}><X size={14} /></button>
          </div>
          <form className="flex items-center gap-2" onSubmit={(e) => {
            e.preventDefault();
            if (searchQuery.trim()) {
              void control("play_track", searchQuery.trim());
              setSearchOpen(false);
              setSearchQuery("");
            }
          }}>
            <input
              autoFocus
              aria-label="Название трека или исполнитель"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Название трека или артист (например: Кино Группа крови)…"
              className="liquid-input min-w-0 flex-1 rounded-xl px-3 py-1.5 text-xs text-ink outline-none placeholder:text-ink-dim"
            />
            <button
              type="submit"
              disabled={!searchQuery.trim()}
              className="rounded-xl bg-accent-grad px-3.5 py-1.5 font-medium text-white shadow-[0_0_16px_rgba(255,100,164,0.4)] disabled:opacity-40"
            >
              Включить
            </button>
          </form>
        </div>
      )}
    </>
  );

  const fraction = (e: PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return r.width > 0 ? Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) : 0;
  };

  const yandex = style === "yandex";
  const background = yandex && bg
    ? `linear-gradient(95deg, color-mix(in srgb, ${bg} 34%, transparent) 0%, rgba(18, 13, 28, 0.55) 55%, rgba(12, 9, 20, 0.35) 100%)`
    : undefined;

  if (!st || st.status !== "ok") {
    const text = !st ? "Загрузка…" : st.status === "no_smtc" ? "Нет доступа к панели медиа Windows (SMTC)"
      : st.status === "starting" ? "Запускается…"
      : st.status === "not_running" ? "Яндекс.Музыка не запущена" : "Ничего не играет";
    return (
      <div ref={ref} className="relative flex h-full items-center gap-4 px-4" style={{ background }} aria-label="Яндекс.Музыка">
        <div className="liquid-subcard grid h-16 w-16 shrink-0 place-items-center rounded-xl text-ink-dim"><ListMusic size={24} /></div>
        <div className="min-w-0 flex-1 text-sm text-ink-dim">{text}</div>
        {bubble}
        {popups}
        {st && st.status !== "no_smtc" && st.status !== "starting" && (
          <div className="flex shrink-0 items-center gap-2">
            <button type="button" onClick={() => setSearchOpen(true)}
                    className="liquid-pill flex shrink-0 items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs text-ink transition-all hover:border-accent/50 hover:text-accent-light">
              <Search size={13} /> Включить трек
            </button>
            <button type="button" onClick={() => void control("open_app")}
                    className="flex shrink-0 items-center gap-1.5 rounded-full bg-accent-grad px-3.5 py-1.5 text-xs font-medium text-white shadow-[0_0_16px_rgba(255,100,164,0.4)] hover:brightness-110">
              <ExternalLink size={13} /> Открыть Яндекс.Музыку
            </button>
          </div>
        )}
        {onMenu && <IconBtn label="Меню панели" onClick={onMenu}><MoreHorizontal size={18} /></IconBtn>}
      </div>
    );
  }

  const pct = drag != null ? drag * 100 : dur > 0 ? Math.min(100, (position / dur) * 100) : 0;
  return (
    <div ref={ref} className="relative flex h-full items-center gap-3 overflow-hidden pl-[18px] pr-3"
         style={{ background }} aria-label="Яндекс.Музыка">
      {/* Динамическое цветовое свечение под обложкой */}
      <div
        aria-hidden
        className="pointer-events-none absolute -left-8 top-1/2 h-36 w-52 -translate-y-1/2 rounded-full blur-3xl transition-all duration-700"
        style={{
          background: bg
            ? `radial-gradient(circle, ${bg}, transparent 72%)`
            : "radial-gradient(circle, rgba(255,100,164,0.28), transparent 72%)",
          opacity: st.playing ? 0.52 : 0.25,
        }}
      />

      <div className="relative shrink-0">
        {st.cover ? (
          <>
            <img src={st.cover} alt="" aria-hidden className="pointer-events-none absolute inset-0 h-16 w-16 scale-125 rounded-2xl opacity-45 blur-xl" />
            <img src={st.cover} alt="" className="relative h-16 w-16 shrink-0 rounded-xl border border-white/[0.12] object-cover shadow-[0_8px_22px_rgba(0,0,0,0.5)]" />
          </>
        ) : (
          <div className="liquid-subcard h-16 w-16 shrink-0 rounded-xl" />
        )}
      </div>

      <div className="relative min-w-0 w-40 shrink">
        <div className="flex items-center gap-1.5">
          <div className="truncate text-sm font-semibold text-ink" title={st.title}>{st.title}</div>
          {st.playing && (
            <span className="inline-flex h-3 shrink-0 items-end gap-[2px]" aria-hidden>
              <span className="eq-bar h-full w-[2px] rounded-full bg-accent-light" style={{ animationDelay: "0ms" }} />
              <span className="eq-bar h-full w-[2px] rounded-full bg-cyan-neural" style={{ animationDelay: "180ms" }} />
              <span className="eq-bar h-full w-[2px] rounded-full bg-purple-neural" style={{ animationDelay: "360ms" }} />
            </span>
          )}
        </div>
        <div className="truncate text-xs text-ink-dim" title={st.artist}>{st.artist || "—"}</div>
      </div>
      {bubble}
      {popups}
      {onMenu && <IconBtn label="Меню панели" onClick={onMenu}><MoreHorizontal size={18} /></IconBtn>}

      <div className="relative mx-auto flex items-center gap-1">
        {show.rating && (
          <IconBtn label="Не нравится" title={st.can_like ? "Не нравится" : `Не нравится. ${st.like_hint}`}
                   dim={!st.can_like} onClick={() => needToken("dislike")}><HeartCrack size={17} /></IconBtn>
        )}
        {show.modes && (
          <IconBtn label="Перемешать" active={!!st.shuffle} onClick={() => void control("shuffle")}><Shuffle size={16} /></IconBtn>
        )}
        <IconBtn label="Предыдущий" title="Клик — в начало трека (после 3 с) или предыдущий; двойной клик — предыдущий трек"
                 onClick={(e) => void control(prevAction(e.detail, position))}><SkipBack size={18} /></IconBtn>
        <button
          type="button"
          aria-label={st.playing ? "Пауза" : "Играть"}
          onClick={() => void control("play_pause")}
          className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-accent-grad text-white shadow-[0_0_24px_rgba(255,100,164,0.58),inset_0_1px_0_rgba(255,255,255,0.28)] transition-all duration-200 hover:scale-105 hover:brightness-110 active:scale-95"
        >
          {st.playing ? <Pause size={19} fill="currentColor" /> : <Play size={19} fill="currentColor" className="translate-x-[1px]" />}
        </button>
        <IconBtn label="Следующий" onClick={() => void control("next")}><SkipForward size={18} /></IconBtn>
        {show.modes && (
          <IconBtn label="Повтор" active={!!st.repeat && st.repeat !== "none"} onClick={() => void control("repeat")}>
            {st.repeat === "track" ? <Repeat1 size={16} /> : <Repeat size={16} />}
          </IconBtn>
        )}
        {show.rating && (
          <IconBtn label={st.liked ? "Убрать лайк" : "Нравится"} active={!!st.liked}
                   title={st.can_like ? (st.liked ? "Убрать лайк" : "Нравится") : `Нравится. ${st.like_hint}`}
                   dim={!st.can_like} onClick={() => needToken("like")}>
            <Heart size={17} fill={st.liked ? "currentColor" : "none"} />
          </IconBtn>
        )}
      </div>

      <div className="relative flex shrink-0 items-center gap-1">
        <IconBtn label="Включить трек" onClick={() => setSearchOpen(true)}><Search size={16} /></IconBtn>
        {show.extras && (
          <>
            <button type="button" title={st.can_lyrics ? "Текст песни" : `Текст. ${st.like_hint}`}
                    className={"rounded-full px-2.5 py-1 text-xs text-ink-dim transition-colors hover:bg-white/[0.06] hover:text-ink " + (st.can_lyrics ? "" : "opacity-35")}
                    onClick={() => needToken("lyrics")}>Текст</button>
            <IconBtn label="Настройки панели" onClick={onMenu}><Settings2 size={16} /></IconBtn>
          </>
        )}
        {show.rating && (
          <IconBtn label="Очередь" title={st.can_like ? "Очередь" : `Очередь. ${st.like_hint}`} dim={!st.can_like}
                   onClick={() => needToken("queue")}><ListMusic size={16} /></IconBtn>
        )}
        <IconBtn label={st.volume === 0 ? "Включить звук" : "Выключить звук"} onClick={() => void control("mute")}
                 disabled={st.volume == null}>
          {st.volume === 0 ? <VolumeX size={16} /> : <Volume2 size={16} />}
        </IconBtn>
        {show.volume && st.volume != null && (
          <input type="range" aria-label="Громкость Яндекс.Музыки" min={0} max={100} step={1} value={st.volume}
                 onChange={(e) => void control("volume", Number(e.target.value))} className="h-1 w-24 accent-accent" />
        )}
      </div>

      {/* Тонкий светящийся прогресс-бар по нижней кромке */}
      <div className="absolute inset-x-0 bottom-0 h-[7px] cursor-pointer" role="slider" aria-label="Позиция"
           aria-valuemin={0} aria-valuemax={Math.round(dur)} aria-valuenow={Math.round(position)}
           aria-valuetext={`${fmt(position)} из ${fmt(dur)}`}
           onPointerDown={(e) => { e.currentTarget.setPointerCapture?.(e.pointerId); setDrag(fraction(e)); }}
           onPointerMove={(e) => { if (drag != null) setDrag(fraction(e)); }}
           onPointerUp={(e) => {
             e.currentTarget.releasePointerCapture?.(e.pointerId);
             if (drag != null && dur) void control("seek", fraction(e) * dur);
             setDrag(null);
           }}>
        <div className="absolute inset-x-0 bottom-0 h-[3px] bg-white/[0.08]" />
        <div
          className="absolute bottom-0 left-0 h-[3px] rounded-r-full bg-gradient-to-r from-purple-neural via-accent to-accent-light shadow-[0_0_12px_rgba(255,100,164,0.8)]"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
