// Виджет «Система»: светящиеся градиентные шкалы CPU/RAM/GPU с tabular-nums и стеклянный список устройств.
import type { Device } from "../../api/types";
import { EmptyState, Loadable } from "../../components/ui";
import { useApp } from "../../store";

/** Цвет нагрузки: спокойно — сакура/циан, высокая (≥85 %) — коралл/предупреждение. */
export function loadTone(v: number | null): string {
  if (v == null) return "rgb(var(--ink-dim))";
  return v >= 85 ? "rgb(var(--warn))" : "rgb(var(--accent))";
}

function Meter({ label, value, accent = "sakura" }: { label: string; value: number | null | undefined; accent?: "sakura" | "purple" | "cyan" }) {
  const v = value == null ? null : Math.max(0, Math.min(100, Math.round(value)));
  const high = v != null && v >= 85;
  const gradient = high
    ? "linear-gradient(90deg, #FF5C7A, #FFB84D)"
    : accent === "cyan"
      ? "linear-gradient(90deg, #5A32B8, #72EFFF)"
      : accent === "purple"
        ? "linear-gradient(90deg, #FF64A4, #C584FF)"
        : "linear-gradient(90deg, #9C22B8, #FF64A4, #FF85B8)";
  const glow = high
    ? "0 0 12px rgba(255, 184, 77, 0.55)"
    : accent === "cyan"
      ? "0 0 12px rgba(114, 239, 255, 0.45)"
      : "0 0 12px rgba(255, 100, 164, 0.48)";

  return (
    <div className="grid grid-cols-[40px_1fr_44px] items-center gap-3 py-1.5">
      <span className="text-[11px] font-semibold tracking-[0.14em] text-ink-dim">{label}</span>
      <div
        className="h-2 overflow-hidden rounded-full border border-white/[0.06] bg-black/40 p-[1px]"
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={v ?? undefined}
      >
        <div
          className="h-full rounded-full transition-[width] duration-500"
          style={{ width: `${v ?? 0}%`, background: gradient, boxShadow: glow }}
        />
      </div>
      <span className="text-right font-mono text-xs font-semibold tabular-nums text-ink">
        {v == null ? "—" : `${v}%`}
      </span>
    </div>
  );
}

function DeviceLine({ d }: { d: Device }) {
  return (
    <li className="liquid-subcard flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs transition-all hover:border-accent/35">
      <span
        className={
          "h-2 w-2 shrink-0 rounded-full " +
          (d.online ? "bg-online shadow-[0_0_8px_rgba(68,232,162,0.75)]" : "bg-ink-dim/60")
        }
      />
      <span className="truncate font-medium text-ink">{d.name}</span>
      <span className="ml-auto shrink-0 font-mono tabular-nums text-ink-dim">
        {d.online ? (d.stats?.battery != null ? `${d.stats.battery}%` : "онлайн") : "офлайн"}
      </span>
    </li>
  );
}

export function SystemWidget() {
  const devices = useApp((s) => s.devices);
  const me = useApp((s) => s.settings?.device_id);
  const loadDevices = useApp((s) => s.loadDevices);
  const self = devices.data.find((d) => d.id === me);
  const others = devices.data.filter((d) => d.id !== me);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3.5 overflow-y-auto px-4 pb-4 pt-3">
      <Loadable status={devices.status} error={devices.error} onRetry={() => void loadDevices()} lines={4}>
        <div className="liquid-subcard flex flex-col rounded-2xl px-3.5 py-2.5">
          <Meter label="CPU" value={self?.stats.cpu} accent="sakura" />
          <Meter label="RAM" value={self?.stats.ram} accent="purple" />
          <Meter label="GPU" value={self?.stats.gpu} accent="cyan" />
        </div>
        <div>
          <div className="mb-2 px-1 text-[10px] font-semibold uppercase tracking-[0.16em] text-ink-dim">
            Устройства
          </div>
          {others.length === 0 ? (
            <EmptyState text="Других устройств нет" />
          ) : (
            <ul className="flex flex-col gap-2">{others.map((d) => <DeviceLine key={d.id} d={d} />)}</ul>
          )}
        </div>
      </Loadable>
    </div>
  );
}
