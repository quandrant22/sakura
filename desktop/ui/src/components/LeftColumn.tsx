// Левая колонка 300 px (фиксированная): витрина 3D Neural Swarm Орба и стеклянная навигация.
import { Brain, Cpu, Home, MicOff, Settings as SettingsIcon, UserRound, Workflow } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";

import { useMediaClient } from "../media/MediaContext";
import { bridge } from "../bridge";
import { useT } from "../i18n";
import type { CoreVisualState } from "../core-gfx/coreFrame";
import { SakuraCore } from "../core-gfx/SakuraCore";
import { STATE_STYLE } from "../core-gfx/stateStyle";
import { usePrefs } from "../layout/prefs";
import { useApp } from "../store";

/** Порядок разделов — Alt+1…6. */
export const SECTION_ORDER = ["home", "devices", "scenarios", "memory", "profile", "settings"] as const;

export type Section = "home" | "devices" | "scenarios" | "memory" | "profile" | "settings";

const MENU: { id: Section; label: string; icon: typeof Home }[] = [
  { id: "home", label: "Главная", icon: Home },
  { id: "devices", label: "Устройства", icon: Cpu },
  { id: "scenarios", label: "Сценарии", icon: Workflow },
  { id: "memory", label: "Память", icon: Brain },
  { id: "profile", label: "Профиль", icon: UserRound },
  { id: "settings", label: "Настройки", icon: SettingsIcon },
];

const STATUS: Record<CoreVisualState, string> = {
  idle: "Онлайн", listening: "Слушаю", thinking: "Думаю", speaking: "Говорю", offline: "Нет связи",
};

/** Долгое нажатие на ядро, мс. */
export const LONG_PRESS_MS = 600;

/** Пояснение под статусом: что именно не так со связью. */
function useLinkDetail(): string {
  const link = useApp((s) => s.link);
  const server = useApp((s) => s.server.online);
  const coreReady = useApp((s) => s.settings?.core_ready ?? true);
  if (link !== "open") return "нет связи с ядром — переподключаюсь…";
  if (!coreReady) return "загружаю распознавание речи…";
  if (!server) return "нет связи с сервером";
  return "";
}

function useVisualState(): CoreVisualState {
  const online = useApp((s) => s.link === "open" && s.server.online);
  const state = useApp((s) => s.coreState);
  return online ? state : "offline";
}

export function CoreCard() {
  const visual = useVisualState();
  const getLevel = useApp((s) => s.getLevel);
  const listenNow = useApp((s) => s.listenNow);
  const toggleMic = useApp((s) => s.toggleMic);
  const mic = useApp((s) => s.settings?.mic_enabled ?? true);
  const mobility = usePrefs((s) => s.mobility);
  const preset = usePrefs((s) => s.preset);
  const detail = useLinkDetail();
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const longFired = useRef(false);
  const st = STATE_STYLE[visual];

  // Короткий клик — «говорить сейчас», долгий — заглушить/включить микрофон.
  const down = () => {
    longFired.current = false;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      longFired.current = true;
      void toggleMic();
    }, LONG_PRESS_MS);
  };
  const up = () => {
    clearTimeout(timer.current);
    if (!longFired.current) void listenNow();
    longFired.current = true;
  };
  const cancel = () => { clearTimeout(timer.current); longFired.current = true; };
  const key = (e: KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); void listenNow(); }
    if (e.key.toLowerCase() === "m") { e.preventDefault(); void toggleMic(); }
  };
  useEffect(() => () => clearTimeout(timer.current), []);

  return (
    <section
      className="liquid-glass relative h-[292px] w-[300px] shrink-0 overflow-hidden rounded-card"
      aria-label="Ядро Сакуры"
    >
      {/* Глубокая витрина с мягкой подсветкой состояния под 3D-Орбом (без устаревших 2D CSS-лепестков) */}
      <div className="pointer-events-none absolute inset-0" aria-hidden>
        <div
          className="absolute inset-0 transition-[background] duration-700"
          style={{
            background: `radial-gradient(85% 65% at 50% 38%, ${st.glow} 0%, rgba(12, 8, 22, 0.25) 58%, transparent 100%)`,
            opacity: visual === "offline" ? 0.35 : 0.72,
          }}
        />
        <div
          className="absolute inset-x-6 top-0 h-px"
          style={{
            background: `linear-gradient(90deg, transparent, ${st.color}80, transparent)`,
          }}
        />
      </div>

      {/* Настоящий 3D Neural Swarm Орб (160 узлов + 3D-синапсы + 14 3D-лепестков) */}
      <div className="pointer-events-none absolute inset-x-0 top-[-12px] flex justify-center">
        <SakuraCore
          state={visual}
          level={getLevel}
          mobility={mobility}
          preset={preset}
          size={236}
          showPetals
        />
      </div>

      {/* Интерактивная зона клика/долгого нажатия поверх сферы */}
      <button
        type="button"
        aria-label="Говорить сейчас. Долгое нажатие или M — выключить микрофон"
        title="Клик — говорить сейчас, удерживать — микрофон"
        onPointerDown={down}
        onPointerUp={up}
        onPointerLeave={cancel}
        onKeyDown={key}
        className="absolute left-[84px] top-[38px] h-[132px] w-[132px] cursor-pointer rounded-full outline-none transition-transform duration-200 active:scale-95 focus-visible:ring-2 focus-visible:ring-accent"
      />

      {/* Живая подпись S A K U R A и неоновый статус */}
      <div className="absolute inset-x-0 bottom-4 text-center">
        <div
          className="font-display text-[17px] font-bold tracking-[0.34em] text-ink"
          style={{ textShadow: `0 0 18px ${st.glow}` }}
        >
          SAKURA
        </div>
        <div className="mt-1.5 flex items-center justify-center" role="status">
          <span
            className="inline-flex items-center gap-2 rounded-full border px-3 py-0.5 text-xs text-ink/90 backdrop-blur-md transition-colors duration-500"
            style={{
              background: "rgba(10, 7, 18, 0.55)",
              borderColor: `${st.color}44`,
              boxShadow: `0 0 14px ${st.glow}`,
            }}
          >
            <span
              className="h-2 w-2 rounded-full transition-colors duration-500"
              style={{ background: st.color, boxShadow: `0 0 9px ${st.color}` }}
            />
            <span className="font-medium">{STATUS[visual]}</span>
            <span className="text-[10px] tracking-wider text-ink-dim" aria-hidden>{st.kana}</span>
            {!mic && (
              <span className="flex items-center gap-1 text-coral-alert">
                <MicOff size={12} /> выкл.
              </span>
            )}
          </span>
        </div>
        {detail && <div className="mt-1 px-4 text-[11px] text-ink-dim">{detail}</div>}
      </div>
    </section>
  );
}

export function MenuCard({ section, onSection }: { section: Section; onSection(s: Section): void }) {
  const client = useMediaClient();
  const [version, setVersion] = useState(__APP_VERSION__);
  const [versionHint, setVersionHint] = useState<string>("");
  const link = useApp((s) => s.link);
  const server = useApp((s) => s.link === "open" && s.server.online);
  const t = useT();
  useEffect(() => {
    let alive = true;
    const applyInfo = (info: { version?: string; branch?: string; commit?: string; source?: string } | null | undefined) => {
      if (!alive || !info?.version) return;
      setVersion(info.version);
      const parts = [info.branch, info.commit, info.source].filter(Boolean);
      if (parts.length) setVersionHint(parts.join(" · "));
    };
    if (link === "open") {
      void client.call<{ version?: string; branch?: string; commit?: string; source?: string }>("app_version")
        .then(applyInfo)
        .catch(() => {});
    } else {
      void bridge().version().then((v) => {
        if (alive && v && v !== "dev" && v !== "1.0.0") setVersion(v);
      });
    }
    const unsub = client.onEvent((ev) => {
      if (ev.type === "version_updated" && typeof ev.version === "string") {
        applyInfo(ev as { version?: string; branch?: string; commit?: string; source?: string });
      }
    });
    return () => { alive = false; unsub(); };
  }, [client, link]);

  return (
    <nav
      aria-label="Меню"
      className="liquid-glass flex min-h-0 w-[300px] flex-1 flex-col rounded-card px-4 py-5 [@media(max-height:860px)]:py-3.5"
    >
      <div className="flex flex-col gap-2 [@media(max-height:860px)]:gap-1">
        {MENU.map(({ id, label, icon: Icon }, i) => {
          const active = section === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => onSection(id)}
              aria-current={active ? "page" : undefined}
              title={`${t(label)} (Alt+${i + 1})`}
              className={
                "group relative flex h-[40px] w-full shrink-0 items-center gap-3 overflow-hidden rounded-xl px-3.5 text-sm transition-all duration-200 " +
                (active
                  ? "border border-accent/30 bg-gradient-to-r from-accent/[0.16] via-purple-neural/[0.10] to-transparent font-medium text-ink shadow-[0_6px_22px_rgba(255,100,164,0.16),inset_0_1px_0_rgba(255,255,255,0.12)]"
                  : "border border-transparent text-ink-dim hover:border-white/[0.06] hover:bg-white/[0.05] hover:text-ink")
              }
            >
              {/* Вертикальный 3px неоновый луч слева у активного пункта */}
              {active && (
                <span
                  aria-hidden
                  className="absolute inset-y-1.5 left-0 w-[3px] rounded-full bg-gradient-to-b from-accent-light via-accent to-purple-neural shadow-[0_0_12px_#FF64A4]"
                />
              )}
              <span
                className={
                  "grid h-7 w-7 shrink-0 place-items-center rounded-lg transition-all duration-200 " +
                  (active
                    ? "bg-accent/15 text-accent-light shadow-[0_0_14px_rgba(255,100,164,0.45)]"
                    : "text-ink-dim group-hover:text-ink")
                }
              >
                <Icon size={17} />
              </span>
              <span className="truncate">{t(label)}</span>
              {active && (
                <span className="ml-auto h-1.5 w-1.5 rounded-full bg-accent-light shadow-[0_0_8px_#FF64A4]" aria-hidden />
              )}
            </button>
          );
        })}
      </div>

      <div className="mt-auto flex h-7 shrink-0 items-center gap-2 border-t border-white/[0.06] px-2 pt-3 text-xs text-ink-dim">
        <span className="truncate font-mono text-[11px] tracking-wide text-ink-dim/90" title={versionHint ? `Sakura v${version} (${versionHint})` : `Sakura v${version}`}>
          Sakura v{version}
        </span>
        <span className="ml-auto flex items-center gap-1.5 text-[11px]">
          <span
            className={
              "h-2 w-2 rounded-full " +
              (server ? "bg-online shadow-[0_0_8px_rgba(68,232,162,0.75)]" : "bg-ink-dim/60")
            }
            role="img"
            aria-label={server ? "Сервер на связи" : "Нет связи с сервером"}
            title={server ? "Сервер на связи" : "Нет связи с сервером"}
          />
        </span>
      </div>
    </nav>
  );
}
