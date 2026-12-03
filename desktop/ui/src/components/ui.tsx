// Общие кирпичики интерфейса «Liquid Obsidian & Neural Sakura»:
// стеклянные карточки, скелетоны, состояния пусто/ошибка/не поддерживается.
import { AlertTriangle, CloudOff, RotateCw } from "lucide-react";
import type { ReactNode } from "react";

import type { LoadStatus } from "../store";

export function Card(props: { title?: ReactNode; icon?: ReactNode; action?: ReactNode; className?: string;
                              children: ReactNode }) {
  return (
    <section
      aria-label={typeof props.title === "string" ? props.title : undefined}
      className={
        "liquid-glass liquid-glass-hover relative flex shrink-0 flex-col overflow-hidden rounded-panel " +
        (props.className ?? "")
      }
    >
      {props.title && (
        <header className="flex items-center gap-2.5 border-b border-white/[0.05] bg-white/[0.015] px-5 py-3.5">
          {props.icon && (
            <span className="grid h-7 w-7 shrink-0 place-items-center rounded-xl bg-accent/15 text-accent-light shadow-[0_0_12px_rgba(255,100,164,0.28)]">
              {props.icon}
            </span>
          )}
          <h2 className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/95">{props.title}</h2>
          {props.action && <div className="ml-auto">{props.action}</div>}
        </header>
      )}
      {props.children}
    </section>
  );
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="space-y-3 p-4" aria-busy="true" aria-label="Загрузка">
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="h-4 animate-pulse rounded-xl bg-white/[0.06]" style={{ width: `${90 - i * 15}%` }} />
      ))}
    </div>
  );
}

export function EmptyState({ text, action }: { text: string; action?: ReactNode }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center text-sm text-ink-dim">
      <div className="rounded-2xl border border-white/[0.06] bg-white/[0.02] px-5 py-4 backdrop-blur-md">
        <span>{text}</span>
        {action && <div className="mt-3 flex justify-center">{action}</div>}
      </div>
    </div>
  );
}

export function ErrorState({ text, onRetry }: { text: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center text-sm text-ink-dim">
      <span className="grid h-10 w-10 place-items-center rounded-2xl border border-accent/30 bg-accent/10 text-accent shadow-[0_0_18px_rgba(255,100,164,0.25)]">
        <AlertTriangle size={18} />
      </span>
      <span>{text}</span>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="liquid-pill flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-medium text-ink transition-all hover:border-accent/55 hover:text-accent-light hover:shadow-[0_0_16px_rgba(255,100,164,0.28)]"
        >
          <RotateCw size={13} /> Повторить
        </button>
      )}
    </div>
  );
}

export function Unsupported() {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-2.5 p-6 text-center text-sm text-ink-dim">
      <span className="grid h-10 w-10 place-items-center rounded-2xl border border-white/[0.07] bg-white/[0.03] text-ink-dim">
        <CloudOff size={18} />
      </span>
      <span>Сервер не поддерживает</span>
    </div>
  );
}

/** Выбор состояния по статусу загрузки: скелетон / ошибка / не поддерживается / содержимое. */
export function Loadable(props: { status: LoadStatus; error?: string; onRetry?: () => void; lines?: number;
                                  children: ReactNode }) {
  if (props.status === "loading" || props.status === "idle") return <Skeleton lines={props.lines} />;
  if (props.status === "unsupported") return <Unsupported />;
  if (props.status === "error") return <ErrorState text={props.error ?? "Ошибка"} onRetry={props.onRetry} />;
  return <>{props.children}</>;
}

export function timeHM(ts: number): string {
  const d = new Date(ts * 1000);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export function agoText(ts: number, now = Date.now() / 1000): string {
  const s = Math.max(0, now - ts);
  if (s < 60) return "только что";
  if (s < 3600) return `${Math.floor(s / 60)} мин назад`;
  if (s < 86400) return `${Math.floor(s / 3600)} ч назад`;
  return `${Math.floor(s / 86400)} дн назад`;
}

const TONES: Record<string, string> = {
  calm: "Спокойное", cheerful: "Весёлое", warm: "Тёплое", playful: "Игривое",
  serious: "Серьёзное", sad: "Грустное", tender: "Нежное", excited: "Воодушевлённое",
};
const MODES: Record<string, string> = { normal: "Обычный", game: "Игровой", focus: "Фокус", night: "Ночной" };

export const toneLabel = (t: string) => TONES[t] ?? (t ? t.charAt(0).toUpperCase() + t.slice(1) : "—");
export const modeLabel = (m: string) => MODES[m] ?? (m || "—");
