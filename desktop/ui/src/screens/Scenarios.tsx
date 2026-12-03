// Экран «Сценарии» в системе Liquid Obsidian & Neural Sakura.
import { Play, Trash2, Workflow } from "lucide-react";
import { useState } from "react";

import { ScenarioBuilder } from "../components/ScenarioBuilder";
import { Card, EmptyState, Loadable } from "../components/ui";
import { errorText, useApp } from "../store";

export function Scenarios() {
  const scenarios = useApp((s) => s.scenarios);
  const load = useApp((s) => s.loadScenarios);
  const run = useApp((s) => s.runScenario);
  const remove = useApp((s) => s.deleteScenario);
  const log = useApp((s) => s.scenarioLog);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const act = async (fn: () => Promise<void>) => { try { await fn(); setNote(null); } catch (e) { setNote(errorText(e)); } };
  return (
    <div className="flex h-full min-h-0 gap-gap">
      <Card title="Сценарии" icon={<Workflow size={16} />} className="min-h-0 flex-1">
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <Loadable status={scenarios.status} error={scenarios.error} onRetry={() => void load()}>
            {scenarios.data.length === 0 ? (
              <EmptyState text="Сценариев пока нет" />
            ) : (
              <ul className="flex flex-col gap-2">
                {scenarios.data.map((sc) => (
                  <li key={sc.id ?? sc.name} className="liquid-subcard flex items-center gap-3 rounded-2xl px-4 py-2.5 text-sm transition-all hover:border-accent/35">
                    <span className={"h-2 w-2 shrink-0 rounded-full " + (sc.enabled ? "bg-online shadow-[0_0_8px_#44E8A2]" : "bg-ink-dim/60")} />
                    <span className="truncate font-medium text-ink">{sc.name}</span>
                    <span className={"ml-auto rounded-full border px-2 py-0.5 text-[10px] font-medium " + (sc.enabled ? "border-online/30 bg-online/10 text-online" : "border-white/[0.07] bg-white/[0.03] text-ink-dim")}>
                      {sc.enabled ? "включён" : "выключен"}
                    </span>
                    {sc.id && (confirm === sc.id ? (
                      <span className="flex items-center gap-1.5 text-xs text-warn">Удалить?
                        <button type="button" onClick={() => { setConfirm(null); void act(() => remove(sc.id as string)); }} className="underline">Да</button>
                        <button type="button" onClick={() => setConfirm(null)} className="text-ink-dim underline">Нет</button></span>
                    ) : (
                      <div className="flex items-center gap-1">
                        <button type="button" aria-label={`Запустить: ${sc.name}`} onClick={() => void act(() => run(sc.id as string))}
                                className="grid h-7 w-7 place-items-center rounded-xl text-ink-dim transition-colors hover:bg-accent/15 hover:text-accent-light"><Play size={14} /></button>
                        <button type="button" aria-label={`Удалить: ${sc.name}`} onClick={() => setConfirm(sc.id as string)}
                                className="grid h-7 w-7 place-items-center rounded-xl text-ink-dim transition-colors hover:bg-warn/15 hover:text-warn"><Trash2 size={14} /></button>
                      </div>
                    ))}
                  </li>
                ))}
              </ul>
            )}
          </Loadable>
          {note && <div role="alert" className="mt-3 rounded-xl border border-warn/30 bg-warn/10 px-3 py-2 text-xs text-warn">{note}</div>}
          {log.length > 0 && (
            <div className="liquid-subcard mt-4 rounded-2xl p-3.5">
              <div className="mb-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-dim">Журнал запусков</div>
              <ul aria-label="Журнал запусков" className="flex flex-col gap-1 font-mono text-xs tabular-nums text-ink-dim">
                {[...log].reverse().slice(0, 30).map((e, i) => (
                  <li key={`${e.run_id}-${e.step}-${i}`} className="truncate">
                    <span className="text-accent-light/85">{new Date(e.ts * 1000).toLocaleTimeString().slice(0, 8)}</span> · {e.run_id} · {e.status === "started" ? "запущен"
                      : e.status === "done" ? "завершён" : `шаг ${e.step + 1}: ${e.status}${e.detail ? ` (${e.detail})` : ""}`}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </Card>
      <div className="min-h-0 w-[420px] shrink-0 overflow-y-auto">
        <ScenarioBuilder />
      </div>
    </div>
  );
}
