// Виджеты каталога в единой системе Liquid Obsidian & Neural Sakura:
// тактильные стеклянные клавиши быстрых действий, уведомления, часы, сервер, сценарии, заметки, фокус-таймер.
import { Camera, Eraser, Eye, Film, Gamepad2, Mic, MicOff, Pause, PhoneCall, Play, RotateCcw, Target, Volume2, Workflow } from "lucide-react";
import { useEffect, useState } from "react";

import { EmptyState, Loadable, modeLabel, timeHM, toneLabel } from "../../components/ui";
import type { WidgetItem } from "../../layout/boardModel";
import { useApp } from "../../store";

export interface WidgetProps {
  item: WidgetItem;
  setSettings(patch: Record<string, unknown>): void;
}

const body = "flex min-h-0 flex-1 flex-col gap-2.5 overflow-y-auto px-4 pb-4 pt-3 text-sm";
const chip =
  "flex items-center gap-2 rounded-xl border border-white/[0.08] bg-gradient-to-b from-white/[0.06] to-white/[0.02] px-3 py-2 text-xs font-medium text-ink/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.08),0_4px_14px_rgba(0,0,0,0.28)] backdrop-blur-md transition-all duration-200 hover:border-accent/50 hover:bg-accent/[0.12] hover:text-ink hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_0_18px_rgba(255,100,164,0.25)] active:scale-95";
const activeChip =
  "flex items-center gap-2 rounded-xl border border-accent/70 bg-gradient-to-br from-accent/25 via-purple-neural/20 to-accent/10 px-3 py-2 text-xs font-semibold text-ink shadow-[inset_0_1px_0_rgba(255,255,255,0.18),0_0_20px_rgba(255,100,164,0.38)] backdrop-blur-md transition-all duration-200 active:scale-95";
const onlineChip =
  "flex items-center gap-2 rounded-xl border border-online/45 bg-gradient-to-br from-online/18 to-online/5 px-3 py-2 text-xs font-semibold text-online shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_0_16px_rgba(68,232,162,0.22)] backdrop-blur-md transition-all duration-200 hover:border-online/70 active:scale-95";

export function ScenariosWidget() {
  const scenarios = useApp((s) => s.scenarios);
  const load = useApp((s) => s.loadScenarios);
  const run = useApp((s) => s.quickAction);
  return (
    <div className={body}>
      <Loadable status={scenarios.status} error={scenarios.error} onRetry={() => void load()} lines={3}>
        {scenarios.data.length === 0 ? <EmptyState text="Сценариев пока нет" /> : (
          <ul className="flex flex-col gap-1.5">
            {scenarios.data.map((sc) => (
              <li key={sc.id ?? sc.name} className="liquid-subcard flex items-center gap-2.5 rounded-xl px-3 py-2 transition-colors hover:border-accent/35">
                <Workflow size={14} className="shrink-0 text-accent-light" />
                <span className="min-w-0 flex-1 truncate text-xs font-medium text-ink" title={sc.name}>{sc.name}</span>
                <button type="button" aria-label={`Запустить «${sc.name}»`} disabled={!sc.id}
                        onClick={() => sc.id && void run("run_scenario", sc.id)}
                        className="grid h-7 w-7 place-items-center rounded-full bg-white/[0.04] text-ink-dim transition-all hover:bg-accent/20 hover:text-accent-light disabled:opacity-40">
                  <Play size={13} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </Loadable>
    </div>
  );
}

function useClock(intervalMs = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), intervalMs);
    return () => clearInterval(t);
  }, [intervalMs]);
  return now;
}

export function TodayWidget() {
  const now = useClock(30_000);
  const status = useApp((s) => s.status);
  return (
    <div className={body}>
      <div className="font-display text-3xl font-bold tracking-wider tabular-nums text-ink drop-shadow-[0_0_16px_rgba(255,100,164,0.3)]">
        {timeHM(now.getTime() / 1000)}
      </div>
      <div className="text-xs capitalize text-ink-dim">
        {now.toLocaleDateString("ru-RU", { weekday: "long", day: "numeric", month: "long" })}
      </div>
      {status.status === "ready" && status.data && (
        <div className="liquid-subcard mt-1 rounded-xl px-3 py-2 text-xs text-ink-dim">
          <div className="font-medium text-accent-light">
            {toneLabel(status.data.tone)} · {modeLabel(status.data.mode)}
          </div>
          {status.data.quote && <p className="mt-1 italic text-ink/90">«{status.data.quote}»</p>}
        </div>
      )}
      {status.status === "unsupported" && <div className="text-xs text-ink-dim">Настроение: сервер не поддерживает</div>}
    </div>
  );
}

export function ServerWidget() {
  const link = useApp((s) => s.link);
  const server = useApp((s) => s.server);
  const device = useApp((s) => s.settings?.device_id);
  const coreReady = useApp((s) => s.settings?.core_ready ?? false);
  const row = (k: string, v: string, ok: boolean) => (
    <div className="liquid-subcard flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs">
      <span className={"h-2 w-2 rounded-full " + (ok ? "bg-online shadow-[0_0_8px_rgba(68,232,162,0.7)]" : "bg-ink-dim")} />
      <span className="text-ink-dim">{k}</span>
      <span className="ml-auto font-mono tabular-nums text-ink">{v}</span>
    </div>
  );
  return (
    <div className={body}>
      {row("Ядро", link === "open" ? (coreReady ? "на связи" : "запускается") : "нет связи", link === "open" && coreReady)}
      {row("Сервер", server.online ? `на связи, протокол v${server.proto ?? "?"}` : "нет связи", server.online)}
      {device && <div className="px-1 text-[11px] font-mono text-ink-dim">Устройство: {device}</div>}
    </div>
  );
}

export function NotesWidget({ item, setSettings }: WidgetProps) {
  const [text, setText] = useState(String(item.settings?.text ?? ""));
  useEffect(() => {
    if (text === (item.settings?.text ?? "")) return;
    const t = setTimeout(() => setSettings({ text }), 500);
    return () => clearTimeout(t);
  }, [text, item.settings?.text, setSettings]);
  return (
    <div className="flex min-h-0 flex-1 p-3">
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value.slice(0, 10_000))}
        aria-label="Заметка"
        placeholder="Заметка…"
        spellCheck
        className="liquid-input min-h-0 flex-1 resize-none rounded-xl p-3 text-sm text-ink outline-none placeholder:text-ink-dim/70"
      />
    </div>
  );
}

export function NotificationsWidget() {
  const items = useApp((s) => s.notifications);
  return (
    <div className={body}>
      {items.length === 0 ? <EmptyState text="Уведомлений пока нет" /> : (
        <ul className="flex flex-col gap-2">
          {items.map((n, i) => {
            const isDiscord = n.text.toLowerCase().includes("discord");
            return (
              <li
                key={`${n.ts}-${i}`}
                className={`rounded-xl border p-3 backdrop-blur-md transition-all duration-200 ${
                  isDiscord
                    ? "border-[#5865F2]/45 bg-[#5865F2]/12 shadow-[0_0_14px_rgba(88,101,242,0.18)] hover:border-[#5865F2]/75"
                    : n.level === "info"
                      ? "liquid-subcard hover:border-accent/35"
                      : "border-accent/50 bg-accent/12 shadow-[0_0_14px_rgba(255,100,164,0.2)] hover:border-accent"
                }`}
              >
                <div className="mb-1 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        isDiscord
                          ? "bg-[#5865F2] shadow-[0_0_6px_#5865F2]"
                          : n.level === "info"
                            ? "bg-cyan-neural shadow-[0_0_6px_#72EFFF]"
                            : "bg-accent shadow-[0_0_6px_#FF64A4]"
                      }`}
                    />
                    <span className="font-mono text-[10px] tabular-nums text-ink-dim">{timeHM(n.ts)}</span>
                  </div>
                  {isDiscord && (
                    <span className="rounded-full border border-[#5865F2]/30 bg-[#5865F2]/20 px-2 py-0.5 text-[9px] font-semibold text-[#9aa2ff]">
                      Discord Call
                    </span>
                  )}
                </div>
                <div className={n.level === "info" ? "text-xs leading-relaxed text-ink/90" : "text-xs font-medium leading-relaxed text-accent-light"}>
                  {n.text}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function FocusTimerWidget({ item }: WidgetProps) {
  const work = Number(item.settings?.work) || 25;
  const rest = Number(item.settings?.rest) || 5;
  const [phase, setPhase] = useState<"work" | "rest">("work");
  const [left, setLeft] = useState(work * 60);
  const [running, setRunning] = useState(false);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setLeft((s) => {
      if (s > 1) return s - 1;
      const next = phase === "work" ? "rest" : "work";
      setPhase(next);
      return (next === "work" ? work : rest) * 60;
    }), 1000);
    return () => clearInterval(t);
  }, [running, phase, work, rest]);
  const reset = () => { setRunning(false); setPhase("work"); setLeft(work * 60); };
  return (
    <div className={body + " items-center justify-center"}>
      <span className="rounded-full border border-white/[0.08] bg-white/[0.04] px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-widest text-accent-light">
        {phase === "work" ? "Работа" : "Отдых"}
      </span>
      <div className="font-display text-3xl font-bold tracking-wider tabular-nums text-ink drop-shadow-[0_0_14px_rgba(255,100,164,0.3)]" role="timer">
        {String(Math.floor(left / 60)).padStart(2, "0")}:{String(left % 60).padStart(2, "0")}
      </div>
      <div className="flex gap-2">
        <button type="button" className={running ? activeChip : chip} onClick={() => setRunning(!running)} aria-label={running ? "Пауза таймера" : "Старт таймера"}>
          {running ? <Pause size={13} /> : <Play size={13} />} {running ? "Пауза" : "Старт"}
        </button>
        <button type="button" className={chip} onClick={reset} aria-label="Сбросить таймер"><RotateCcw size={13} /></button>
      </div>
    </div>
  );
}

export function QuickActionsWidget() {
  const quick = useApp((s) => s.quickAction);
  const mic = useApp((s) => s.settings?.mic_enabled ?? true);
  const toggleMic = useApp((s) => s.toggleMic);
  const game = useApp((s) => s.gameMode);
  const setGame = useApp((s) => s.setGameMode);
  const listen = useApp((s) => s.listenNow);
  return (
    <div className="flex min-h-0 flex-1 flex-wrap content-start gap-2 overflow-y-auto px-4 pb-4 pt-3">
      <button type="button" className={chip} onClick={() => void listen()}><Volume2 size={13} className="text-accent-light" /> Говорить</button>
      <button type="button" className={chip} onClick={() => void quick("screenshot")}><Camera size={13} className="text-cyan-neural" /> Скриншот</button>
      <button type="button" className={chip} onClick={() => void quick("clip_that")}><Film size={13} className="text-purple-neural" /> Клип 30с</button>
      <button type="button" className={chip} onClick={() => void quick("clear_ink")}><Eraser size={13} className="text-accent-light" /> Чернила</button>
      <button type="button" className={chip} onClick={() => void quick("toggle_call_mode")}><PhoneCall size={13} className="text-cyan-neural" /> Звонок</button>
      <button type="button" className={chip} onClick={() => void quick("toggle_watch_along")}><Eye size={13} className="text-purple-neural" /> Вместе</button>
      <button type="button" className={chip} onClick={() => void quick("focus_mode")}><Target size={13} className="text-accent-light" /> Фокус</button>
      <button type="button" className={mic ? onlineChip : activeChip} aria-pressed={!mic} onClick={() => void toggleMic()}>
        {mic ? <Mic size={13} /> : <MicOff size={13} className="text-accent-light" />} {mic ? "Микрофон вкл." : "Микрофон выкл."}
      </button>
      <button type="button" className={game ? activeChip : chip} aria-pressed={game} onClick={() => void setGame(!game)}>
        <Gamepad2 size={13} className={game ? "text-accent-light" : "text-ink-dim"} /> Игровой режим
      </button>
    </div>
  );
}
