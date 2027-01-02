import {
  Activity,
  Bot,
  Eraser,
  Eye,
  Film,
  Gamepad2,
  Headphones,
  HeartPulse,
  PenTool,
  PhoneCall,
  Sliders,
  Sparkles,
  Volume2,
} from "lucide-react";
import { useEffect, useState } from "react";

import type { WidgetProps } from "./SmallWidgets";
import { useMediaClient } from "../../media/MediaContext";
import { useApp } from "../../store";

export function CompanionWidget(_props: WidgetProps) {
  const client = useMediaClient();
  const quick = useApp((s) => s.quickAction);
  const s = useApp((s) => s.settings);
  const game = useApp((s) => s.gameMode);
  const setGameMode = useApp((s) => s.setGameMode);

  const [callActive, setCallActive] = useState(false);
  const [watchActive, setWatchActive] = useState(false);
  const [callerName, setCallerName] = useState("");
  const [loading, setLoading] = useState(false);
  const [recentGameEvent, setRecentGameEvent] = useState<string | null>(null);

  // Initial fetch of companion status
  useEffect(() => {
    let alive = true;
    client
      .call<{ call_mode: boolean; watch_along: boolean; caller_name: string }>("companion_status")
      .then((res) => {
        if (alive && res) {
          setCallActive(res.call_mode);
          setWatchActive(res.watch_along);
          setCallerName(res.caller_name || "");
        }
      })
      .catch(() => {});

    // Listen to real-time events
    const unreg = client.onEvent((ev) => {
      if (ev.type === "gamesense_event") {
        setRecentGameEvent(typeof ev.kind === "string" && ev.kind || "alert");
        setTimeout(() => setRecentGameEvent(null), 3500);
      }
    });

    return () => {
      alive = false;
      unreg();
    };
  }, [client]);

  const handleToggleCall = async () => {
    if (loading) return;
    setLoading(true);
    try {
      const res = await client.call<{ active: boolean }>("quick_action", { id: "toggle_call_mode" });
      if (res && typeof res.active === "boolean") {
        setCallActive(res.active);
      } else {
        setCallActive((prev) => !prev);
      }
    } catch {
      await quick("toggle_call_mode");
      setCallActive((prev) => !prev);
    } finally {
      setLoading(false);
    }
  };

  const handleToggleWatch = async () => {
    try {
      const res = await client.call<{ active: boolean }>("quick_action", { id: "toggle_watch_along" });
      if (res && typeof res.active === "boolean") {
        setWatchActive(res.active);
      } else {
        setWatchActive((prev) => !prev);
      }
    } catch {
      await quick("toggle_watch_along");
      setWatchActive((prev) => !prev);
    }
  };

  const handleToggleGame = async () => {
    try {
      await setGameMode(!game);
    } catch {
      await quick("toggle_game_mode");
    }
  };

  const voiceVol = typeof s?.voice_volume === "number" ? s.voice_volume : 50;
  const cableVol = typeof s?.cable_volume === "number" ? s.cable_volume : 85;

  const updateVol = (key: "voice_volume" | "cable_volume", val: number) => {
    void client.call("settings_set", { key, value: val });
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 pb-4 pt-3 text-xs select-none">
      {/* 1. Header / AI Companion & Husk Bridge */}
      <div className="relative shrink-0 overflow-hidden rounded-2xl border border-white/[0.06] bg-gradient-to-br from-panel2/90 via-panel2/60 to-panel/80 p-3 shadow-soft backdrop-blur-md transition-all duration-300 hover:border-accent/40">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <div className="grid h-7 w-7 shrink-0 place-items-center rounded-xl bg-accent/15 text-accent shadow-[0_0_12px_rgba(255,42,133,0.3)]">
              <Bot size={15} />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                <span className="truncate">Companion Suite</span>
                <span className="hidden truncate text-[10px] font-normal text-ink-dim sm:inline">(Capri &amp; Husk AI)</span>
              </div>
              <p className="truncate text-[10px] text-ink-dim" title="Клипы, GameSense, чернила Ink и вызовы">
                Клипы, GameSense, чернила Ink и вызовы
              </p>
            </div>
          </div>
          <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-online/20 bg-online/10 px-2 py-0.5 text-[10px] font-medium text-online shadow-sm">
            <span className="h-1.5 w-1.5 rounded-full bg-online animate-pulse" />
            Active
          </span>
        </div>
      </div>

      {/* 2. GameSense & Gaming Hero Card */}
      <div
        className={`relative shrink-0 overflow-hidden rounded-2xl border transition-all duration-300 p-3 shadow-soft backdrop-blur-md ${
          game
            ? "border-accent/80 bg-accent/10 shadow-[0_0_20px_rgba(255,42,133,0.25)]"
            : "border-line/70 bg-panel2/60 hover:border-line"
        }`}
      >
        <div className="flex items-center justify-between gap-2.5">
          <div className="flex min-w-0 items-center gap-2.5">
            <div
              className={`grid h-8 w-8 shrink-0 place-items-center rounded-xl transition-all ${
                game
                  ? "bg-accent text-white shadow-[0_0_14px_rgba(255,42,133,0.6)]"
                  : "bg-panel text-ink-dim"
              }`}
            >
              <Gamepad2 size={16} />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="truncate text-xs font-semibold text-ink">
                  {game ? "Игровой режим" : "GameSense"}
                </span>
                {game && (
                  <span className="shrink-0 rounded-full bg-accent/20 px-1.5 py-0.2 text-[9px] font-bold text-accent uppercase tracking-wider animate-pulse">
                    LIVE
                  </span>
                )}
                {recentGameEvent && (
                  <span className="shrink-0 rounded-full bg-red-500/20 px-1.5 py-0.2 text-[9px] font-bold text-red-400 uppercase tracking-wider animate-bounce">
                    {recentGameEvent === "hurt" ? "Урон!" : recentGameEvent === "flash" ? "Вспышка!" : "Смерть!"}
                  </span>
                )}
              </div>
              <p className="truncate text-[10px] text-ink-dim" title={game ? "Анализ экрана: урон, вспышки, авто-клипы и фразы Сакуры" : "Мгновенные выкрики при уроне и буфер клипов MP4"}>
                {game
                  ? "Анализ экрана: урон, вспышки, авто-клипы и фразы Сакуры"
                  : "Мгновенные выкрики при уроне и буфер клипов MP4"}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => void handleToggleGame()}
            className={`shrink-0 rounded-full px-3 py-1.5 text-xs font-semibold transition-all duration-200 cursor-pointer ${
              game
                ? "bg-accent text-white shadow-[0_0_15px_rgba(255,42,133,0.5)] hover:brightness-110 active:scale-95"
                : "border border-line/80 bg-panel text-ink hover:border-accent hover:text-accent active:scale-95"
            }`}
          >
            {game ? "В игре" : "Включить"}
          </button>
        </div>
      </div>

      {/* 3. Discord Call Mode Card */}
      <div
        className={`relative shrink-0 overflow-hidden rounded-2xl border transition-all duration-300 p-3 shadow-soft backdrop-blur-md ${
          callActive
            ? "border-accent/80 bg-accent/10 shadow-[0_0_20px_rgba(255,42,133,0.2)]"
            : "border-white/[0.06] bg-panel2/60 hover:border-line"
        }`}
      >
        <div className="flex items-center justify-between gap-2.5">
          <div className="flex min-w-0 items-center gap-2.5">
            <div
              className={`grid h-7 w-7 shrink-0 place-items-center rounded-xl transition-all ${
                callActive
                  ? "bg-accent text-white shadow-[0_0_12px_rgba(255,42,133,0.5)]"
                  : "bg-panel text-ink-dim"
              }`}
            >
              <PhoneCall size={14} />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="truncate text-xs font-semibold text-ink">
                  {callActive ? "В звонке Discord" : "Звонок Discord"}
                </span>
                {callActive && (
                  <span className="shrink-0 rounded-full bg-accent/20 px-1.5 py-0.2 text-[9px] font-bold text-accent uppercase tracking-wider animate-pulse">
                    LIVE
                  </span>
                )}
              </div>
              <p className="truncate text-[10px] text-ink-dim">
                {callActive
                  ? callerName
                    ? `Слушает: ${callerName} · говорит в кабель`
                    : "Слушает друзей и отвечает в кабель"
                  : "Перенаправляет речь Сакуры в виртуальный кабель Discord"}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => void handleToggleCall()}
            className={`shrink-0 rounded-full px-3 py-1 text-[11px] font-semibold transition-all duration-200 cursor-pointer ${
              callActive
                ? "bg-accent text-white shadow-[0_0_15px_rgba(255,42,133,0.5)] hover:brightness-110 active:scale-95"
                : "border border-white/[0.06] bg-panel text-ink hover:border-accent hover:text-accent active:scale-95"
            }`}
          >
            {callActive ? "Завершить" : "Войти"}
          </button>
        </div>
      </div>

      {/* 4. Interactive Actions (Clips, Screen Ink, Watch) */}
      <div className="shrink-0 rounded-2xl border border-white/[0.06] bg-panel2/50 p-3 shadow-soft backdrop-blur-md">
        <div className="mb-2 flex items-center justify-between text-xs font-semibold text-ink">
          <div className="flex min-w-0 items-center gap-1.5">
            <Activity size={13} className="shrink-0 text-accent" />
            <span className="truncate">Экранный интерактив</span>
          </div>
        </div>

        <div className="grid grid-cols-[repeat(auto-fit,minmax(66px,1fr))] gap-1.5">
          {/* 1. Clip That */}
          <button
            type="button"
            onClick={() => void quick("clip_that")}
            title="Сохранить последние 30 секунд геймплея в MP4"
            className="flex flex-col items-center justify-center gap-1 rounded-xl border border-white/[0.06] bg-panel/70 py-2 px-1 text-ink-dim transition-all duration-200 hover:border-accent hover:text-ink hover:shadow-[0_0_12px_rgba(255,42,133,0.2)] active:scale-95 cursor-pointer"
          >
            <Film size={14} className="text-accent" />
            <span className="text-[10px] font-medium">Откат 30с</span>
          </button>

          {/* 2. Draw Ink */}
          <button
            type="button"
            onClick={() => void quick("draw_demo_ink")}
            title="Нарисовать неоновую указку поверх экрана"
            className="flex flex-col items-center justify-center gap-1 rounded-xl border border-white/[0.06] bg-panel/70 py-2 px-1 text-ink-dim transition-all duration-200 hover:border-accent hover:text-ink hover:shadow-[0_0_12px_rgba(255,42,133,0.2)] active:scale-95 cursor-pointer"
          >
            <PenTool size={14} className="text-accent" />
            <span className="text-[10px] font-medium">Чернила</span>
          </button>

          {/* 3. Clear Ink */}
          <button
            type="button"
            onClick={() => void quick("clear_ink")}
            title="Стереть рисунок с экрана"
            className="flex flex-col items-center justify-center gap-1 rounded-xl border border-white/[0.06] bg-panel/70 py-2 px-1 text-ink-dim transition-all duration-200 hover:border-accent hover:text-ink active:scale-95 cursor-pointer"
          >
            <Eraser size={14} className="text-ink-dim" />
            <span className="text-[10px] font-medium">Стереть</span>
          </button>

          {/* 4. Watch Along */}
          <button
            type="button"
            onClick={() => void handleToggleWatch()}
            title="Режим совместного просмотра"
            className={`flex flex-col items-center justify-center gap-1 rounded-xl border py-2 px-1 transition-all duration-200 active:scale-95 cursor-pointer ${
              watchActive
                ? "border-accent bg-accent/15 text-accent shadow-[0_0_12px_rgba(255,42,133,0.25)]"
                : "border-white/[0.06] bg-panel/70 text-ink-dim hover:border-accent hover:text-ink"
            }`}
          >
            <Eye size={14} className={watchActive ? "text-accent" : "text-ink-dim"} />
            <span className="text-[10px] font-medium">Смотреть</span>
          </button>
        </div>
      </div>

      {/* 5. Audio Routing & Volume Mixer */}
      <div className="shrink-0 rounded-2xl border border-white/[0.06] bg-panel2/50 p-3 shadow-soft backdrop-blur-md">
        <div className="mb-2 flex items-center justify-between gap-2 text-xs font-semibold text-ink">
          <div className="flex min-w-0 items-center gap-1.5">
            <Sliders size={13} className="shrink-0 text-accent" />
            <span className="truncate">Микшер громкости</span>
          </div>
          <span className="shrink-0 text-[10px] font-normal text-ink-dim">
            {callActive ? "Кабель активен" : "Кабель заглушен"}
          </span>
        </div>

        <div className="flex flex-col gap-2">
          {/* Headphones Slider */}
          <div className="flex flex-col gap-1.5 rounded-xl border border-white/[0.06] bg-panel/70 px-2.5 py-2">
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-1.5">
                <Headphones size={13} className="shrink-0 text-accent" />
                <span className="truncate text-[11px] font-medium text-ink" title="Наушники">Наушники</span>
              </div>
              <span className="shrink-0 font-mono text-[11px] font-semibold tabular-nums text-accent-light">
                {voiceVol}%
              </span>
            </div>
            <input
              type="range"
              min="0"
              max="100"
              step="5"
              value={voiceVol}
              aria-label="Громкость в наушниках"
              onChange={(e) => updateVol("voice_volume", Number(e.target.value))}
              className="h-1.5 w-full cursor-pointer accent-accent"
            />
          </div>

          {/* Cable Slider */}
          <div
            className={`flex flex-col gap-1.5 rounded-xl border px-2.5 py-2 transition-all ${
              callActive
                ? "border-accent/40 bg-accent/10"
                : "border-white/[0.06] bg-panel/70 opacity-80"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-1.5">
                <Volume2
                  size={13}
                  className={callActive ? "shrink-0 text-accent" : "shrink-0 text-ink-dim"}
                />
                <span className="truncate text-[11px] font-medium text-ink" title="Discord кабель">Discord кабель</span>
              </div>
              <span
                className={`shrink-0 font-mono text-[11px] font-semibold tabular-nums ${
                  callActive ? "text-accent-light" : "text-ink-dim"
                }`}
              >
                {cableVol}%
              </span>
            </div>
            <input
              type="range"
              min="0"
              max="100"
              step="5"
              value={cableVol}
              aria-label="Громкость в Discord кабеле"
              onChange={(e) => updateVol("cable_volume", Number(e.target.value))}
              className="h-1.5 w-full cursor-pointer accent-accent"
            />
          </div>
        </div>
      </div>

      {/* 6. Health & Care Metrics */}
      <div className="shrink-0 rounded-2xl border border-white/[0.06] bg-panel2/50 p-3 shadow-soft backdrop-blur-md">
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-1.5 text-xs font-semibold text-ink">
            <HeartPulse size={13} className="shrink-0 text-accent" />
            <span className="truncate">Забота о здоровье (Care)</span>
          </div>
          <Sparkles size={12} className="shrink-0 text-accent" />
        </div>

        <div className="grid grid-cols-[repeat(auto-fit,minmax(115px,1fr))] gap-2 text-[11px]">
          <div className="flex items-center justify-between gap-1.5 rounded-xl border border-white/[0.06] bg-panel/70 px-2.5 py-1.5">
            <span className="truncate text-ink-dim">💧 Вода</span>
            <span className="shrink-0 font-semibold text-online">В норме</span>
          </div>
          <div className="flex items-center justify-between gap-1.5 rounded-xl border border-white/[0.06] bg-panel/70 px-2.5 py-1.5">
            <span className="truncate text-ink-dim">🧘 Разминка</span>
            <span className="shrink-0 font-semibold text-ink">~45 мин</span>
          </div>
          <div className="flex items-center justify-between gap-1.5 rounded-xl border border-white/[0.06] bg-panel/70 px-2.5 py-1.5">
            <span className="truncate text-ink-dim">👀 Глаза 20/20</span>
            <span className="shrink-0 font-semibold text-accent">Активно</span>
          </div>
          <div className="flex items-center justify-between gap-1.5 rounded-xl border border-white/[0.06] bg-panel/70 px-2.5 py-1.5">
            <span className="truncate text-ink-dim">🌙 Сон</span>
            <span className="shrink-0 font-semibold text-ink">до 01:00</span>
          </div>
        </div>
      </div>
    </div>
  );
}
