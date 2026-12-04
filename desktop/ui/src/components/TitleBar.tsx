// Верхняя панель: стеклянный логотип SAKURA слева, сегментная панель доски в центре,
// стеклянные кнопки уведомлений и окна справа; пустое место — перетаскивание окна.
import { ActionCenter } from "./ControlSafety";
import { Copy, Headphones, Minus, Square, Volume2, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";

import { bridge } from "../bridge";
import { useApp } from "../store";
import { SakuraLogo } from "./SakuraLogo";

/** center — содержимое центра (страницы доски на главной); пустое место остаётся перетаскиванием окна. */
export function TitleBar({ center }: { center?: ReactNode }) {
  const [maximized, setMaximized] = useState(false);

  useEffect(() => {
    void bridge().window.isMaximized().then(setMaximized);
    return bridge().window.onMaximized(setMaximized);
  }, []);

  return (
    <header className="drag flex h-[78px] shrink-0 items-center gap-gap bg-transparent px-edge">
      <div className="liquid-pill flex h-[44px] w-[300px] shrink-0 items-center gap-3 rounded-2xl px-4">
        <span className="grid h-7 w-7 place-items-center rounded-xl bg-accent/15 shadow-[0_0_14px_rgba(255,100,164,0.32)]">
          <SakuraLogo size={22} />
        </span>
        <span className="font-display text-sm font-bold tracking-logo text-ink">SAKURA</span>
        <span className="ml-auto rounded-full border border-white/[0.08] bg-white/[0.04] px-2 py-0.5 font-display text-[9px] tracking-[0.2em] text-accent-light/90">
          NEURAL
        </span>
      </div>

      {/* Центр: страницы доски (кнопки — no-drag); всё пустое — перетаскивание окна. */}
      {center ?? <div className="h-full flex-1" />}

      <div className="no-drag flex items-center gap-2.5">
        <HeadphonesModeButton />
        <ActionCenter />
        <WinButton label="Свернуть" onClick={() => void bridge().window.minimize()}>
          <Minus size={17} />
        </WinButton>
        <WinButton label={maximized ? "Восстановить" : "Развернуть"}
                   onClick={() => void bridge().window.toggleMaximize().then(setMaximized)}>
          {maximized ? <Copy size={15} /> : <Square size={15} />}
        </WinButton>
        <WinButton label="Закрыть" danger onClick={() => void bridge().window.close()}>
          <X size={17} />
        </WinButton>
      </div>
    </header>
  );
}

function HeadphonesModeButton() {
  const headphones = useApp((s) => Boolean(s.settings?.headphones_mode ?? true));
  const toggle = useApp((s) => s.toggleHeadphonesMode);
  const label = headphones
    ? "Режим наушников (естественное перебивание голосом) — нажми для режима колонок"
    : "Режим колонок (защита от эха и заиканий) — нажми для режима наушников";
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={headphones}
      title={label}
      onClick={() => void toggle()}
      className={
        "liquid-pill flex h-[42px] items-center gap-2 rounded-2xl px-3 text-xs font-medium transition-all duration-200 active:scale-95 " +
        (headphones
          ? "border-accent/40 bg-accent/15 text-accent-light shadow-[0_0_16px_rgba(255,100,164,0.22)] hover:border-accent/60 hover:bg-accent/20"
          : "text-ink-dim hover:border-white/[0.16] hover:bg-white/[0.08] hover:text-ink")
      }
    >
      {headphones ? <Headphones size={16} /> : <Volume2 size={16} />}
      <span>{headphones ? "Наушники" : "Колонки"}</span>
    </button>
  );
}

function WinButton(props: { label: string; danger?: boolean; onClick(): void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={props.label}
      title={props.label}
      onClick={props.onClick}
      className={
        "liquid-pill grid h-[42px] w-[42px] place-items-center rounded-2xl text-ink-dim transition-all duration-200 active:scale-95 " +
        (props.danger
          ? "hover:border-coral-alert/60 hover:bg-coral-alert/20 hover:text-white hover:shadow-[0_0_18px_rgba(255,92,122,0.40)]"
          : "hover:border-white/[0.16] hover:bg-white/[0.08] hover:text-ink")
      }
    >
      {props.children}
    </button>
  );
}
