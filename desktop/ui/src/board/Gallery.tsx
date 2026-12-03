// Галерея виджетов («+ Виджет»): панель справа — поиск, фильтры, карточки с описанием и предпросмотром
// размера, кнопки S/M/L; клик — добавить в первую свободную позицию, перетаскивание — на нужное место.
import { Search, X } from "lucide-react";
import { useState } from "react";

import { canAdd, CATALOG, type Category, type Size, WIDGET_TYPES, type WidgetType } from "../layout/boardModel";
import { usePrefs } from "../layout/prefs";
import { VIEWS } from "./registry";

export const GALLERY_MIME = "application/x-sakura-widget";
const FILTERS: Record<Category | "all", string> = { all: "Все", media: "Медиа", system: "Система", assistant: "Ассистент" };

/** Схема размера: прямоугольник w×h в масштабе 24 колонок. */
function Preview({ w, h }: { w: number; h: number }) {
  return (
    <div className="flex h-10 w-16 items-end rounded bg-panel p-1" aria-hidden="true">
      <div className="rounded-sm bg-accent-grad opacity-80" style={{ width: `${(w / 24) * 100}%`, height: `${Math.min(100, (h / 31) * 100)}%` }} />
    </div>
  );
}

export function Gallery({ onClose, onAdd, onDragType }: {
  onClose(): void; onAdd(type: WidgetType, size: Size): void; onDragType(v: { type: WidgetType; size: Size } | null): void;
}) {
  const board = usePrefs((s) => s.board);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Category | "all">("all");
  const list = WIDGET_TYPES.filter((t) => {
    const m = CATALOG[t];
    const text = `${m.title} ${m.description}`.toLowerCase();
    return (filter === "all" || m.category === filter) && (!q.trim() || text.includes(q.trim().toLowerCase()));
  });

  return (
    <aside aria-label="Галерея виджетов"
           className="stage-in liquid-glass absolute inset-y-0 right-0 z-30 flex w-[310px] flex-col overflow-hidden rounded-card shadow-soft">
      <header className="flex items-center gap-2 border-b border-white/[0.06] bg-white/[0.015] px-4 py-3">
        <h2 className="text-xs font-semibold uppercase tracking-[0.14em] text-ink">Виджеты</h2>
        <button type="button" onClick={onClose} aria-label="Закрыть галерею" className="ml-auto rounded-lg p-1 text-ink-dim hover:bg-white/[0.07] hover:text-ink"><X size={15} /></button>
      </header>
      <label className="liquid-input mx-4 mt-3 flex items-center gap-2 rounded-xl px-3 py-1.5">
        <Search size={14} className="text-ink-dim" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Поиск" aria-label="Поиск виджета"
               className="min-w-0 flex-1 bg-transparent text-xs text-ink outline-none placeholder:text-ink-dim focus-visible:shadow-none" />
      </label>
      <div className="flex flex-wrap gap-1 px-4 py-2.5" role="radiogroup" aria-label="Фильтр">
        {(Object.keys(FILTERS) as (Category | "all")[]).map((f) => (
          <button key={f} type="button" role="radio" aria-checked={filter === f} onClick={() => setFilter(f)}
                  className={"rounded-full px-2.5 py-1 text-xs font-medium transition-all " + (filter === f ? "bg-accent-grad text-white shadow-[0_0_12px_rgba(255,100,164,0.35)]" : "text-ink-dim hover:bg-white/[0.06] hover:text-ink")}>
            {FILTERS[f]}</button>
        ))}
      </div>
      <ul className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-4 pb-4">
        {list.map((t) => {
          const m = CATALOG[t];
          const allowed = canAdd(board, t);
          return (
            <li key={t} draggable={allowed} aria-label={m.title}
                onDragStart={(e) => {
                  e.dataTransfer.setData(GALLERY_MIME, JSON.stringify({ type: t, size: "M" }));
                  e.dataTransfer.setData("text/plain", "");
                  onDragType({ type: t, size: "M" });
                }}
                onDragEnd={() => onDragType(null)}
                className={"liquid-subcard rounded-2xl p-3 transition-all " + (allowed ? "cursor-grab hover:border-accent/40" : "opacity-55")}>
              <div className="flex items-center gap-2">
                <span className="grid h-6 w-6 place-items-center rounded-lg bg-accent/15 text-accent-light">{VIEWS[t].icon}</span>
                <span className="text-xs font-semibold text-ink">{m.title}</span>
                <div className="ml-auto"><Preview {...m.sizes.M} /></div>
              </div>
              <p className="mt-1.5 text-[11px] leading-relaxed text-ink-dim">{m.description}{m.singleton ? " · один на страницу" : ""}</p>
              <div className="mt-2.5 flex items-center gap-1.5">
                {allowed ? (["S", "M", "L"] as Size[]).map((s) => (
                  <button key={s} type="button" onClick={() => onAdd(t, s)} aria-label={`Добавить «${m.title}» ${s}`}
                          className="rounded-lg border border-white/[0.09] bg-white/[0.04] px-2.5 py-0.5 text-[11px] font-medium text-ink-dim transition-all hover:border-accent/55 hover:bg-accent/15 hover:text-ink">{s}</button>
                )) : <span className="text-[11px] text-ink-dim">уже на странице</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </aside>
  );
}
