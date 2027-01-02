// Виджет «Музыка» в стиле Liquid Obsidian & Neural Sakura:
// мягкое динамическое свечение под обложкой, круглая кнопка Play с сакуровой аурой,
// тонкий светящийся прогресс-бар и встроенная медиатека / Яндекс.Музыка.
import { FileText, Heart, Pause, Play, Repeat, Repeat1, Shuffle, SkipBack, SkipForward, ThumbsDown, Volume2, VolumeX } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";

import { Cover } from "../../components/media/Cover";
import { MusicView } from "../../components/media/MusicView";
import { BAR_STYLES, MUSIC_SOURCES, type MusicBarStyle, type MusicSource, usePrefs } from "../../layout/prefs";
import { useMediaMeta, useMusic } from "../../media/MediaContext";
import { fmtTime } from "../../media/types";
import { prevAction } from "./music/barLogic";
import { YandexBar } from "./music/YandexBar";

const iconBase = "grid h-8 w-8 place-items-center rounded-full transition-all duration-200 hover:bg-white/[0.06] disabled:opacity-35";
const iconBtn = `${iconBase} text-ink-dim hover:text-ink`;
const iconOn = `${iconBase} text-accent-light drop-shadow-[0_0_8px_rgba(255,100,164,0.6)]`;
const LIBRARY_FROM_PX = 220;

function useHeight<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [h, setH] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => setH(e?.contentRect.height ?? 0));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, h] as const;
}

function BarMenu({ onClose }: { onClose(): void }) {
  const source = usePrefs((p) => p.musicSource);
  const style = usePrefs((p) => p.musicBarStyle);
  const set = usePrefs((p) => p.set);
  const opt = (on: boolean) =>
    "rounded-full px-2.5 py-1 text-xs transition-all " +
    (on ? "bg-accent-grad text-white shadow-[0_0_12px_rgba(255,100,164,0.4)]" : "text-ink-dim hover:bg-white/[0.06] hover:text-ink");
  return (
    <div role="menu" aria-label="Меню панели музыки" onMouseLeave={onClose}
         className="stage-in liquid-glass absolute right-2 top-2 z-20 flex flex-col gap-1.5 rounded-2xl p-2.5 shadow-soft">
      <div className="flex items-center gap-1">
        <span className="w-16 text-[11px] text-ink-dim">Источник</span>
        {(Object.keys(MUSIC_SOURCES) as MusicSource[]).map((k) => (
          <button key={k} type="button" role="menuitemradio" aria-checked={source === k} className={opt(source === k)}
                  onClick={() => { set("musicSource", k); onClose(); }}>{MUSIC_SOURCES[k]}</button>
        ))}
      </div>
      <div className="flex items-center gap-1">
        <span className="w-16 text-[11px] text-ink-dim">Стиль</span>
        {(Object.keys(BAR_STYLES) as MusicBarStyle[]).map((k) => (
          <button key={k} type="button" role="menuitemradio" aria-checked={style === k} className={opt(style === k)}
                  onClick={() => set("musicBarStyle", k)}>{BAR_STYLES[k]}</button>
        ))}
      </div>
    </div>
  );
}

/** Медиатека Сакуры / встроенная Яндекс.Музыка — премиальный плеер. */
function LocalBar({ onMenu }: { onMenu?(): void }) {
  const queue = useMusic((s) => s.queue);
  const status = useMusic((s) => s.status);
  const position = useMusic((s) => s.position);
  const duration = useMusic((s) => s.duration);
  const volume = useMusic((s) => s.volume);
  const muted = useMusic((s) => s.muted);
  const cover = useMusic((s) => s.cover);
  const error = useMusic((s) => s.error);
  const a = useMusic((s) => s);
  const t = queue.index >= 0 ? queue.items[queue.index] : undefined;
  const none = !t;
  const isYandex = t?.source === "yandex";
  const liked = useMusic((s) => (t ? s.likedIds.has(t.id) : false));
  const coverSrc = t?.cover ?? (t ? cover : null);
  // Плавный scrubbing без отскока ползунка назад от timeupdate во время перетаскивания.
  const [scrubPos, setScrubPos] = useState<number | null>(null);
  const displayPos = scrubPos !== null ? scrubPos : position;
  const pct = duration > 0 ? Math.min(100, (displayPos / duration) * 100) : 0;
  const commitScrub = () => {
    if (scrubPos !== null) {
      a.seek(scrubPos);
      setScrubPos(null);
    }
  };

  return (
    <div className="relative flex h-[100px] shrink-0 items-center gap-3 overflow-hidden py-[18px] pl-[18px] pr-4" aria-label="Мини-плеер">
      {/* Мягкое динамическое свечение под обложкой текущего трека */}
      <div
        aria-hidden
        className="pointer-events-none absolute -left-8 top-1/2 h-36 w-56 -translate-y-1/2 rounded-full blur-3xl transition-opacity duration-700"
        style={{
          background: status === "playing"
            ? "radial-gradient(circle, rgba(255,100,164,0.34), rgba(197,132,255,0.18) 55%, transparent 75%)"
            : "radial-gradient(circle, rgba(197,132,255,0.14), transparent 72%)",
        }}
      />
      <div className="relative shrink-0">
        {coverSrc && (
          <img
            src={coverSrc}
            alt=""
            aria-hidden
            className="pointer-events-none absolute inset-0 h-16 w-16 scale-125 rounded-2xl opacity-45 blur-xl"
          />
        )}
        <Cover src={coverSrc} className="relative h-16 w-16 !rounded-xl border border-white/[0.10] shadow-[0_8px_20px_rgba(0,0,0,0.45)]" />
      </div>
      <div className="relative w-36 min-w-0">
        <div className="flex items-center gap-1.5">
          <div className="truncate text-sm font-semibold text-ink">{t?.title ?? "Ничего не играет"}</div>
          {status === "playing" && (
            <span className="inline-flex h-3 items-end gap-[2px] shrink-0" aria-hidden>
              <span className="eq-bar h-full w-[2px] rounded-full bg-accent-light" style={{ animationDelay: "0ms" }} />
              <span className="eq-bar h-full w-[2px] rounded-full bg-cyan-neural" style={{ animationDelay: "180ms" }} />
              <span className="eq-bar h-full w-[2px] rounded-full bg-purple-neural" style={{ animationDelay: "360ms" }} />
            </span>
          )}
        </div>
        <div className="truncate text-xs text-ink-dim">{t ? error ?? (t.artist || "—") : "Выберите трек"}</div>
      </div>

      <div className="relative flex items-center gap-1">
        {isYandex && (
          <>
            <button type="button" aria-label={liked ? "Убрать лайк" : "Лайк"} title={liked ? "Убрать лайк" : "Мне нравится"} aria-pressed={liked}
                    onClick={() => void a.toggleLike()} className={liked ? iconOn : iconBtn}>
              <Heart size={16} fill={liked ? "currentColor" : "none"} />
            </button>
            <button type="button" aria-label="Дизлайк" title="Не нравится: следующий трек" onClick={() => void a.dislike()} className={iconBtn}>
              <ThumbsDown size={16} />
            </button>
          </>
        )}
        <button type="button" aria-label="Перемешать" title="Перемешать" aria-pressed={queue.shuffle} onClick={a.toggleShuffle}
                className={queue.shuffle ? iconOn : iconBtn}><Shuffle size={15} /></button>
        <button type="button" aria-label="Предыдущий" disabled={none}
                title="Клик — в начало трека (после 3 с) или предыдущий; двойной клик — предыдущий трек"
                onClick={(e) => void (prevAction(e.detail, position) === "restart" ? a.seek(0) : e.detail >= 2 ? a.prevTrack() : a.prev())}
                className={iconBtn}><SkipBack size={18} /></button>
        <button type="button" aria-label={status === "playing" ? "Пауза" : "Играть"} disabled={none} onClick={() => void a.toggle()}
                className="grid h-11 w-11 place-items-center rounded-full bg-accent-grad text-white shadow-[0_0_24px_rgba(255,100,164,0.55),inset_0_1px_0_rgba(255,255,255,0.28)] transition-all duration-200 hover:scale-105 hover:brightness-110 active:scale-95 disabled:opacity-35 disabled:shadow-none">
          {status === "playing" ? <Pause size={18} fill="currentColor" /> : <Play size={18} fill="currentColor" className="translate-x-[1px]" />}
        </button>
        <button type="button" aria-label="Следующий" disabled={none} onClick={() => void a.next()} className={iconBtn}><SkipForward size={18} /></button>
        <button type="button" aria-pressed={queue.repeat !== "off"} onClick={a.cycleRepeat}
                aria-label={queue.repeat === "one" ? "Повтор: один трек" : queue.repeat === "all" ? "Повтор: вся очередь" : "Повтор выключен"}
                title={queue.repeat === "one" ? "Повтор: один трек" : queue.repeat === "all" ? "Повтор: вся очередь" : "Повтор выключен"}
                className={queue.repeat !== "off" ? iconOn : iconBtn}>
          {queue.repeat === "one" ? <Repeat1 size={15} /> : <Repeat size={15} />}
        </button>
        {isYandex && (
          <button type="button" aria-label="Текст песни" title="Текст песни" onClick={() => void a.showLyrics()} className={iconBtn}>
            <FileText size={15} />
          </button>
        )}
      </div>

      <div className="relative flex min-w-[90px] flex-1 items-center gap-2 text-[11px] font-mono text-ink-dim">
        <span className="w-9 text-right tabular-nums">{fmtTime(displayPos)}</span>
        <div className="relative flex flex-1 items-center">
          <div className="pointer-events-none h-1 w-full overflow-hidden rounded-full bg-white/[0.08]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-purple-neural via-accent to-accent-light shadow-[0_0_10px_rgba(255,100,164,0.7)]"
              style={{ width: `${pct}%` }}
            />
          </div>
          <input type="range" aria-label="Позиция" min={0} max={duration || 0} step={0.5} disabled={none}
                 value={Math.min(displayPos, duration || 0)}
                 onPointerDown={() => setScrubPos(position)}
                 onChange={(e) => {
                   const v = Number(e.target.value);
                   if (scrubPos !== null) setScrubPos(v);
                   else a.seek(v);
                 }}
                 onPointerUp={commitScrub}
                 onBlur={commitScrub}
                 className="absolute inset-0 h-full w-full cursor-pointer opacity-0" />
        </div>
        <span className="w-9 tabular-nums">{fmtTime(duration)}</span>
      </div>

      <div className="relative flex w-28 shrink-0 items-center gap-1">
        <button type="button" aria-label={muted ? "Включить звук" : "Выключить звук"} onClick={a.toggleMute} className={iconBtn}>
          {muted ? <VolumeX size={16} /> : <Volume2 size={16} />}
        </button>
        <input type="range" aria-label="Громкость" min={0} max={1} step={0.01} value={volume}
               onChange={(e) => a.setVolume(Number(e.target.value))} className="h-1 min-w-0 flex-1 accent-accent" />
      </div>
      {onMenu && <button type="button" aria-label="Меню панели" onClick={onMenu} className={iconBtn}>…</button>}
    </div>
  );
}

export function MusicWidget() {
  const pref = usePrefs((p) => p.musicSource);
  const mediaSettings = useMediaMeta((m) => m.settings);
  const embedded = !!mediaSettings?.music_yandex;
  // Пока media_settings ещё не пришли при подключении, не переключаемся на внешний пульт YandexBar.
  const source = embedded || mediaSettings === null ? "sakura" : pref;
  const [ref, height] = useHeight<HTMLDivElement>();
  const [menu, setMenu] = useState(false);
  const toggle = () => setMenu((m) => !m);

  return (
    <div ref={ref} className="relative flex h-full flex-col">
      {source === "yandex" ? (
        <div className="h-full min-h-0"><YandexBar onMenu={toggle} /></div>
      ) : (
        <>
          <LocalBar onMenu={embedded ? undefined : toggle} />
          {height >= LIBRARY_FROM_PX && (
            <div className="flex min-h-0 flex-1 border-t border-white/[0.06] p-3 pl-0">
              <MusicView />
            </div>
          )}
        </>
      )}
      {menu && <BarMenu onClose={() => setMenu(false)} />}
    </div>
  );
}
