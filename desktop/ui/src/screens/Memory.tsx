// Экран «Память» в системе Liquid Obsidian & Neural Sakura.
import { Brain, Check, Pencil, Search, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Card, EmptyState, Skeleton } from "../components/ui";
import { useMediaClient } from "../media/MediaContext";
import { errorKind, errorText } from "../store";

export interface MemoryItem { id: string; category: string; text: string; ts: number }
interface MemoryReply { items: MemoryItem[]; total: number; counts: Record<string, number> }

const CATEGORY: Record<string, string> = { preferences: "Предпочтения", facts: "Факты", bookmarks: "Закладки" };

export function Memory() {
  const client = useMediaClient();
  const [data, setData] = useState<MemoryReply | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error" | "unsupported">("loading");
  const [error, setError] = useState("");
  const [cat, setCat] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  const request = useCallback(async (msg: Record<string, unknown> & { type: string }) => {
    try {
      const r = await client.server<MemoryReply>(msg);
      setState("ready");
      return r;
    } catch (e) {
      const kind = errorKind(e);
      setState(kind === "unsupported" ? "unsupported" : "error");
      setError(kind === "unsupported" ? "Сервер ещё не поддерживает «Память»" : errorText(e));
      return null;
    }
  }, [client]);

  useEffect(() => {
    let alive = true;
    const msg = q.trim() ? { type: "memory_search", q: q.trim() } : { type: "memory_list", ...(cat ? { category: cat } : {}) };
    client.server<MemoryReply>(msg).then(
      (r) => { if (alive) { setData(r); setState("ready"); } },
      (e: unknown) => {
        if (!alive) return;
        const kind = errorKind(e);
        setState(kind === "unsupported" ? "unsupported" : "error");
        setError(kind === "unsupported" ? "Сервер ещё не поддерживает «Память»" : errorText(e));
      },
    );
    return () => { alive = false; };
  }, [client, cat, q, tick]);

  const save = async () => {
    if (!editing) return;
    await request({ type: "memory_update", id: editing.id, text: editing.text });
    setEditing(null);
    setTick((t) => t + 1);
  };
  const remove = async (id: string) => {
    await request({ type: "memory_delete", id });
    setConfirm(null);
    setTick((t) => t + 1);
  };

  return (
    <Card title="Память" icon={<Brain size={16} />} className="h-full min-h-0">
      <div className="flex min-h-0 flex-1 flex-col gap-3 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <label className="liquid-input flex flex-1 items-center gap-2 rounded-xl px-3 py-1.5">
            <Search size={14} className="text-ink-dim" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Поиск по памяти" aria-label="Поиск по памяти"
                   className="flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-ink-dim/75 focus-visible:shadow-none" />
          </label>
          <div className="liquid-pill flex flex-wrap items-center gap-1 rounded-xl p-1">
            {[null, ...Object.keys(data?.counts ?? {})].map((c) => (
              <button key={c ?? "all"} type="button" onClick={() => setCat(c)} aria-pressed={cat === c}
                      className={"rounded-lg px-3 py-1 text-xs font-medium transition-all " + (cat === c ? "border border-accent/40 bg-accent/20 text-ink shadow-[0_0_12px_rgba(255,100,164,0.22)]" : "text-ink-dim hover:text-ink")}>
                {c ? `${CATEGORY[c] ?? c} · ${data?.counts[c]}` : "Все"}
              </button>
            ))}
          </div>
        </div>
        {state === "loading" && <Skeleton lines={5} />}
        {(state === "error" || state === "unsupported") && (
          <div role="alert" className="liquid-subcard rounded-2xl border-warn/35 p-4 text-sm text-warn">{error}
            {state === "error" && <button type="button" onClick={() => setTick((t) => t + 1)} className="ml-2 underline">Повторить</button>}
          </div>
        )}
        {state === "ready" && data && data.items.length === 0 && <EmptyState text="Ничего не найдено" />}
        <ul aria-label="Записи памяти" className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto">
          {state === "ready" && data?.items.map((m) => (
            <li key={m.id} className="liquid-subcard flex items-start gap-2.5 rounded-2xl px-3.5 py-2.5 text-sm transition-all hover:border-accent/35">
              <span className="mt-0.5 shrink-0 rounded-full border border-purple-neural/30 bg-purple-neural/12 px-2.5 py-0.5 text-[11px] font-medium text-purple-neural">
                {CATEGORY[m.category] ?? m.category}
              </span>
              {editing?.id === m.id ? (
                <input autoFocus value={editing.text} onChange={(e) => setEditing({ id: m.id, text: e.target.value })}
                       onKeyDown={(e) => { if (e.key === "Enter") void save(); if (e.key === "Escape") setEditing(null); }}
                       aria-label="Текст записи" className="liquid-input flex-1 rounded-xl px-2.5 py-1 text-ink outline-none" />
              ) : <span className="flex-1 leading-relaxed text-ink/95">{m.text}</span>}
              {editing?.id === m.id ? (
                <div className="flex items-center gap-1">
                  <button type="button" aria-label="Сохранить" onClick={() => void save()} className="grid h-7 w-7 place-items-center rounded-lg text-online hover:bg-online/15"><Check size={15} /></button>
                  <button type="button" aria-label="Отмена" onClick={() => setEditing(null)} className="grid h-7 w-7 place-items-center rounded-lg text-ink-dim hover:bg-white/[0.08]"><X size={15} /></button>
                </div>
              ) : confirm === m.id ? (
                <span className="flex items-center gap-2 text-xs text-warn">Удалить?
                  <button type="button" onClick={() => void remove(m.id)} className="underline">Да</button>
                  <button type="button" onClick={() => setConfirm(null)} className="text-ink-dim underline">Нет</button>
                </span>
              ) : (
                <div className="flex items-center gap-0.5">
                  <button type="button" aria-label={`Изменить: ${m.text}`} onClick={() => setEditing({ id: m.id, text: m.text })}
                          className="grid h-7 w-7 place-items-center rounded-lg text-ink-dim transition-colors hover:bg-white/[0.08] hover:text-ink"><Pencil size={14} /></button>
                  <button type="button" aria-label={`Удалить: ${m.text}`} onClick={() => setConfirm(m.id)}
                          className="grid h-7 w-7 place-items-center rounded-lg text-ink-dim transition-colors hover:bg-warn/15 hover:text-warn"><Trash2 size={14} /></button>
                </div>
              )}
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}
