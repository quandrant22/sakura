// Рамка виджета Liquid Obsidian Glass: заголовок-ручка, меню «⋮» и ПКМ, тонкий верхний 1px блик.
import { ChevronDown, ChevronUp, GripVertical, MoreVertical, Pin, X } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useState } from "react";

export const DRAG_HANDLE = "widget-handle";
export const NO_DRAG = "widget-nodrag";

export interface WidgetActions {
  remove(): void;
  duplicate?(): void;
  toggleLock(): void;
  toggleCollapse(): void;
  popout?(): void;
  reset(): void;
  settings?(): void;
  nudge(dx: number, dy: number, resize: boolean): void;
}

interface Props {
  title: string;
  icon?: ReactNode;
  editing: boolean;
  fixed: boolean;
  pinned: boolean;
  collapsed: boolean;
  bare?: boolean;
  actions: WidgetActions;
  children: ReactNode;
}

const ARROWS: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

function Menu({ title, pinned, collapsed, actions, onClose }: {
  title: string; pinned: boolean; collapsed: boolean; actions: WidgetActions; onClose(): void;
}) {
  const item = "w-full rounded-xl px-3 py-1.5 text-left text-xs text-ink/90 transition-colors hover:bg-white/[0.08] hover:text-ink disabled:opacity-40";
  const run = (fn?: () => void) => () => { fn?.(); onClose(); };
  return (
    <div role="menu" aria-label={`Меню виджета «${title}»`} onMouseLeave={onClose}
         className={NO_DRAG + " stage-in liquid-glass absolute right-2 top-11 z-30 w-52 rounded-2xl p-1.5 shadow-soft"}>
      <button type="button" role="menuitem" className={item} disabled={!actions.settings} onClick={run(actions.settings)}>Настройки</button>
      <button type="button" role="menuitem" className={item} disabled={!actions.duplicate} onClick={run(actions.duplicate)}>Дублировать</button>
      <button type="button" role="menuitem" className={item} onClick={run(actions.toggleLock)}>{pinned ? "Открепить" : "Закрепить"}</button>
      <button type="button" role="menuitem" className={item} onClick={run(actions.toggleCollapse)}>
        {collapsed ? "Развернуть" : "Свернуть до заголовка"}</button>
      <button type="button" role="menuitem" className={item} disabled={!actions.popout} onClick={run(actions.popout)}>В отдельное окно</button>
      <button type="button" role="menuitem" className={item} onClick={run(actions.reset)}>Сбросить виджет</button>
      <div className="my-1 h-px bg-white/[0.07]" />
      <button type="button" role="menuitem" className={item + " !text-coral-alert hover:!bg-coral-alert/15"} onClick={run(actions.remove)}>Убрать</button>
    </div>
  );
}

export function Widget({ title, icon, editing, fixed, pinned, collapsed, bare, actions, children }: Props) {
  const [menu, setMenu] = useState(false);
  const handle = fixed ? "" : DRAG_HANDLE + " cursor-grab active:cursor-grabbing ";
  const onKey = (e: KeyboardEvent) => {
    const d = ARROWS[e.key];
    if (!editing || !e.altKey || !d) return;
    e.preventDefault();
    actions.nudge(d[0], d[1], e.shiftKey);
  };
  const remove = (
    <button type="button" onClick={actions.remove} aria-label={`Убрать виджет «${title}»`} title="Убрать с доски"
            className={NO_DRAG + " grid h-7 w-7 shrink-0 place-items-center rounded-xl text-ink-dim transition-colors hover:bg-coral-alert/15 hover:text-coral-alert"}>
      <X size={15} />
    </button>
  );
  const menuBtn = (
    <button type="button" onClick={() => setMenu(!menu)} aria-label={`Меню виджета «${title}»`} aria-haspopup="menu"
            className={NO_DRAG + " grid h-7 w-7 shrink-0 place-items-center rounded-xl text-ink-dim transition-colors hover:bg-white/[0.08] hover:text-ink"}>
      <MoreVertical size={15} />
    </button>
  );
  const ring = editing ? "ring-1 ring-accent/60 shadow-[0_0_24px_rgba(255,100,164,0.22)] " : "";
  const common = {
    "aria-label": title,
    tabIndex: editing ? 0 : -1,
    onKeyDown: onKey,
    onContextMenu: (e: React.MouseEvent) => { e.preventDefault(); setMenu(true); },
  };

  if (bare && !collapsed) {
    return (
      <section {...common} className={"liquid-glass liquid-glass-hover relative flex h-full overflow-hidden rounded-card outline-none focus-visible:ring-2 focus-visible:ring-accent " + ring}>
        {!fixed && (
          <div className={handle + "grid w-5 shrink-0 place-items-center text-ink-dim/55 transition-colors hover:text-ink"} title="Перетащить">
            <GripVertical size={14} />
          </div>
        )}
        <div className="min-w-0 flex-1">{children}</div>
        {editing && <div className="flex flex-col gap-1 p-1">{remove}{menuBtn}</div>}
        {menu && <Menu title={title} pinned={pinned} collapsed={collapsed} actions={actions} onClose={() => setMenu(false)} />}
      </section>
    );
  }
  return (
    <section {...common} className={"liquid-glass liquid-glass-hover relative flex h-full flex-col overflow-hidden rounded-card outline-none focus-visible:ring-2 focus-visible:ring-accent " + ring}>
      <header className={handle + "flex h-11 shrink-0 select-none items-center gap-2.5 border-b border-white/[0.05] bg-white/[0.015] px-4"} onDoubleClick={actions.toggleCollapse}>
        {icon && (
          <span className="grid h-6 w-6 shrink-0 place-items-center rounded-lg bg-accent/15 text-accent-light shadow-[0_0_12px_rgba(255,100,164,0.30)]">
            {icon}
          </span>
        )}
        <h2 className="min-w-0 truncate text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/90">{title}</h2>
        {pinned && <Pin size={12} className="shrink-0 text-accent-light/80" aria-label="закреплён" />}
        <div className={NO_DRAG + " ml-auto flex items-center gap-0.5"}>
          <button type="button" onClick={actions.toggleCollapse} aria-label={collapsed ? "Развернуть" : "Свернуть"}
                  className="grid h-7 w-7 place-items-center rounded-xl text-ink-dim transition-colors hover:bg-white/[0.08] hover:text-ink">
            {collapsed ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
          </button>
          {menuBtn}
          {editing && remove}
        </div>
      </header>
      {!collapsed && <div className="flex min-h-0 flex-1 flex-col overflow-hidden">{children}</div>}
      {menu && <Menu title={title} pinned={pinned} collapsed={collapsed} actions={actions} onClose={() => setMenu(false)} />}
    </section>
  );
}
