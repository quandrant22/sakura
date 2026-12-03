// Страницы доски и инструменты в центре верхней панели:
// единый стеклянный сегментированный пилл для вкладок + стеклянные кнопки справа (включая плавающий Орб).
import { LayoutGrid, Lock, MoreHorizontal, Orbit, Plus, Unlock, X } from "lucide-react";
import { useEffect, useState } from "react";

import { bridge } from "../bridge";
import {
  addPage, deletePage, movePage, PRESETS, renamePage, resetPage, setActivePage, validateBoard,
} from "../layout/boardModel";
import { usePrefs } from "../layout/prefs";

const toolBase =
  "no-drag liquid-pill flex h-9 items-center gap-1.5 rounded-xl px-3 text-xs font-medium transition-all duration-200 active:scale-95 disabled:opacity-40 ";
const toolIdle = toolBase + "text-ink-dim hover:border-accent/35 hover:text-ink hover:shadow-[0_0_16px_rgba(255,100,164,0.18)]";
const toolActive =
  toolBase +
  "!border-accent/55 !bg-accent/15 text-accent-light shadow-[0_0_18px_rgba(255,100,164,0.32),inset_0_1px_0_rgba(255,255,255,0.14)]";

function BoardMenu({ onClose }: { onClose(): void }) {
  const mode = usePrefs((s) => s.boardMode);
  const auto = usePrefs((s) => s.autoGamePage);
  const board = usePrefs((s) => s.board);
  const set = usePrefs((s) => s.set);
  const update = usePrefs((s) => s.updateBoard);
  const [msg, setMsg] = useState<string | null>(null);
  const item = "w-full rounded-xl px-3 py-2 text-left text-xs text-ink/90 transition-colors hover:bg-white/[0.08] hover:text-ink";
  const doImport = async () => {
    const text = await bridge().layout.importFile();
    if (!text) return;
    try {
      update(() => validateBoard(JSON.parse(text)));
      setMsg("Раскладка загружена");
    } catch {
      setMsg("Файл не похож на раскладку Сакуры");
    }
  };
  return (
    <div role="menu" aria-label="Меню доски" onMouseLeave={onClose}
         className="no-drag stage-in liquid-glass absolute right-0 top-11 z-50 w-64 rounded-2xl p-1.5 shadow-soft">
      <button type="button" role="menuitem" className={item} onClick={() => { update((b) => resetPage(b)); onClose(); }}>
        Сбросить раскладку страницы</button>
      <button type="button" role="menuitemcheckbox" aria-checked={mode === "pack"} className={item}
              onClick={() => set("boardMode", mode === "pack" ? "free" : "pack")}>
        Режим: {mode === "pack" ? "авто-упаковка" : "свободно"}</button>
      <button type="button" role="menuitemcheckbox" aria-checked={auto} className={item}
              onClick={() => set("autoGamePage", !auto)}>
        {auto ? "✓ " : ""}Запущена игра → страница «Игры»</button>
      <div className="my-1 h-px bg-white/[0.07]" />
      <button type="button" role="menuitem" className={item}
              onClick={() => void bridge().layout.exportFile(JSON.stringify(board, null, 1)).then((ok) => setMsg(ok ? "Сохранено" : null))}>
        Экспорт раскладки…</button>
      <button type="button" role="menuitem" className={item} onClick={() => void doImport()}>Импорт раскладки…</button>
      {msg && <div role="status" className="px-3 py-1 text-[11px] text-accent-light">{msg}</div>}
    </div>
  );
}

export function BoardBar({ galleryOpen, onGallery }: { galleryOpen: boolean; onGallery(): void }) {
  const board = usePrefs((s) => s.board);
  const editing = usePrefs((s) => s.editing);
  const locked = usePrefs((s) => s.locked);
  const set = usePrefs((s) => s.set);
  const setEditing = usePrefs((s) => s.setEditing);
  const update = usePrefs((s) => s.updateBoard);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [menu, setMenu] = useState(false);
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [orbOn, setOrbOn] = useState(false);

  useEffect(() => {
    void bridge().orb.getState().then((s) => setOrbOn(s.visible));
    return bridge().orb.onState((s) => setOrbOn(s.visible));
  }, []);

  return (
    <div className="flex min-w-0 flex-1 items-center gap-2">
      {/* Стеклянный сегментированный пилл вкладок доски */}
      <nav
        aria-label="Страницы доски"
        className="no-drag liquid-pill flex min-w-0 items-center gap-1 overflow-x-auto rounded-2xl p-1"
      >
        {board.pages.map((p, i) => {
          const active = p.id === board.active_page;
          return (
            <div
              key={p.id}
              draggable
              onDragStart={() => setDragFrom(i)}
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => { if (dragFrom != null) update((b) => movePage(b, dragFrom, i)); setDragFrom(null); }}
              className={
                "group relative flex h-8 shrink-0 items-center rounded-xl transition-all duration-200 " +
                (active
                  ? "border border-accent/40 bg-gradient-to-b from-accent/20 to-purple-neural/15 shadow-[0_0_16px_rgba(255,100,164,0.28),inset_0_1px_0_rgba(255,255,255,0.16)]"
                  : "border border-transparent hover:bg-white/[0.06]")
              }
            >
              {renaming === p.id ? (
                <input
                  autoFocus
                  defaultValue={p.name}
                  aria-label="Название страницы"
                  onBlur={(e) => { update((b) => renamePage(b, p.id, e.target.value)); setRenaming(null); }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") (e.target as HTMLInputElement).blur();
                    if (e.key === "Escape") setRenaming(null);
                  }}
                  className="liquid-input h-7 w-28 rounded-lg px-2 text-xs text-ink outline-none"
                />
              ) : (
                <button
                  type="button"
                  aria-current={active ? "page" : undefined}
                  title={`Ctrl+${i + 1}; двойной щелчок — переименовать`}
                  onClick={() => update((b) => setActivePage(b, p.id))}
                  onDoubleClick={() => setRenaming(p.id)}
                  className={"px-3.5 text-xs transition-colors " + (active ? "font-semibold text-ink" : "text-ink-dim hover:text-ink")}
                >
                  {p.name}
                </button>
              )}
              {board.pages.length > 1 && (
                <button
                  type="button"
                  aria-label={`Удалить страницу «${p.name}»`}
                  onClick={() => {
                    if (window.confirm(`Удалить страницу «${p.name}» со всеми виджетами?`)) update((b) => deletePage(b, p.id));
                  }}
                  className="mr-1 hidden h-5 w-5 place-items-center rounded-lg text-ink-dim hover:bg-white/10 hover:text-accent group-hover:grid"
                >
                  <X size={11} />
                </button>
              )}
            </div>
          );
        })}
        <div className="relative">
          <button
            type="button"
            className="no-drag grid h-8 w-8 place-items-center rounded-xl text-ink-dim transition-colors hover:bg-white/[0.08] hover:text-ink"
            aria-label="Новая страница"
            title="Новая страница"
            onClick={() => setAdding(!adding)}
          >
            <Plus size={14} />
          </button>
          {adding && (
            <div role="menu" aria-label="Новая страница из пресета" onMouseLeave={() => setAdding(false)}
                 className="stage-in liquid-glass absolute left-0 top-10 z-50 w-44 rounded-2xl p-1.5 shadow-soft">
              {Object.entries(PRESETS).map(([key, name]) => (
                <button
                  key={key}
                  type="button"
                  role="menuitem"
                  className="w-full rounded-xl px-3 py-1.5 text-left text-xs text-ink/90 hover:bg-white/[0.08] hover:text-ink"
                  onClick={() => { update((b) => addPage(b, name, key)); setAdding(false); }}
                >
                  {name}
                </button>
              ))}
            </div>
          )}
        </div>
      </nav>

      <div className="h-full flex-1" />

      <button type="button" className={galleryOpen ? toolActive : toolIdle} aria-pressed={galleryOpen} onClick={onGallery}>
        <Plus size={14} className={galleryOpen ? "text-accent-light" : "text-accent"} /> Виджет
      </button>
      <button type="button" className={editing ? toolActive : toolIdle} aria-pressed={editing} disabled={locked} onClick={() => setEditing(!editing)}>
        <LayoutGrid size={14} /> {editing ? "Готово" : "Правка"}
      </button>
      <button
        type="button"
        className={orbOn ? toolActive : toolIdle}
        aria-pressed={orbOn}
        aria-label="Плавающий Орб"
        title={orbOn ? "Скрыть плавающий 3D-Орб" : "Показать плавающий 3D-Орб поверх рабочего стола"}
        onClick={() => void bridge().orb.toggle().then(setOrbOn)}
      >
        <Orbit size={15} className={orbOn ? "text-accent-light" : "text-cyan-neural"} />
      </button>
      <button
        type="button"
        className={locked ? toolActive : toolIdle}
        aria-pressed={locked}
        aria-label={locked ? "Снять замок доски" : "Закрепить доску"}
        title={locked ? "Снять замок" : "Закрепить доску"}
        onClick={() => { set("locked", !locked); setEditing(false); }}
      >
        {locked ? <Lock size={14} /> : <Unlock size={14} />}
      </button>
      <div className="relative">
        <button type="button" className={toolIdle + " !px-2.5"} aria-label="Меню доски" title="Меню доски" onClick={() => setMenu(!menu)}>
          <MoreHorizontal size={15} />
        </button>
        {menu && <BoardMenu onClose={() => setMenu(false)} />}
      </div>
    </div>
  );
}
