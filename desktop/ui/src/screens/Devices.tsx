// Экран «Устройства» в системе Liquid Obsidian & Neural Sakura.
import { BatteryCharging, BatteryMedium, Cpu, Headphones, Laptop, Monitor, Smartphone, Tablet, Wifi } from "lucide-react";

import type { Device } from "../api/types";
import { agoText, Card, EmptyState, Loadable } from "../components/ui";
import { useApp } from "../store";

const KIND_ICON = { pc: Laptop, phone: Smartphone, tablet: Tablet, headphones: Headphones, other: Monitor } as const;
const KIND_LABEL = { pc: "ПК", phone: "телефон", tablet: "планшет", headphones: "наушники", other: "устройство" } as const;

function Metric({ label, value }: { label: string; value: number | null | undefined }) {
  if (value === null || value === undefined) return null;
  return (
    <span className="inline-flex items-center gap-1 rounded-lg border border-white/[0.07] bg-white/[0.03] px-2 py-0.5 whitespace-nowrap font-mono text-[11px] tabular-nums">
      <span className="text-ink-dim">{label}</span>
      <span className="font-semibold text-ink">{Math.round(value)}%</span>
    </span>
  );
}

function DeviceRow({ d, thisDevice }: { d: Device; thisDevice: boolean }) {
  const Icon = KIND_ICON[d.kind] ?? Monitor;
  const s = d.stats ?? {};
  return (
    <li className="liquid-subcard flex items-center gap-3.5 rounded-2xl px-4 py-3 transition-all duration-200 hover:border-accent/35">
      <span
        className={
          "grid h-10 w-10 shrink-0 place-items-center rounded-xl border " +
          (d.online
            ? "border-accent/35 bg-accent/15 text-accent-light shadow-[0_0_16px_rgba(255,100,164,0.28)]"
            : "border-white/[0.07] bg-white/[0.03] text-ink-dim")
        }
      >
        <Icon size={18} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 truncate text-sm font-medium text-ink">
          <span className="truncate">{d.name}</span>
          <span className="text-xs font-normal text-ink-dim">({KIND_LABEL[d.kind] ?? d.kind})</span>
          {d.focus && (
            <span className="rounded-full border border-accent/40 bg-accent/15 px-2 py-px text-[10px] font-semibold uppercase tracking-wider text-accent-light">
              в фокусе
            </span>
          )}
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-ink-dim">
          <span
            className={
              "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 " +
              (d.online
                ? "border-online/30 bg-online/10 text-online"
                : "border-white/[0.07] bg-white/[0.03] text-ink-dim")
            }
          >
            <span className={"h-1.5 w-1.5 rounded-full " + (d.online ? "bg-online shadow-[0_0_6px_#44E8A2]" : "bg-ink-dim/60")} />
            {d.online ? "Онлайн" : "Офлайн"}
          </span>
          {d.online && thisDevice && (
            <>
              <Metric label="CPU" value={s.cpu} />
              <Metric label="RAM" value={s.ram} />
              <Metric label="GPU" value={s.gpu} />
            </>
          )}
          {d.online && d.kind === "phone" && (
            <>
              {s.battery != null && (
                <span className="inline-flex items-center gap-1 rounded-lg border border-white/[0.07] bg-white/[0.03] px-2 py-0.5 font-mono tabular-nums">
                  {s.charging ? <BatteryCharging size={12} className="text-online" /> : <BatteryMedium size={12} className="text-cyan-neural" />}
                  <span className="text-ink">{s.battery}%</span>
                </span>
              )}
              {s.wifi && (
                <span className="inline-flex items-center gap-1 rounded-lg border border-white/[0.07] bg-white/[0.03] px-2 py-0.5">
                  <Wifi size={12} className="text-cyan-neural" /> {s.wifi}
                </span>
              )}
              {s.signal != null && <span className="font-mono tabular-nums">Сеть {s.signal}/4</span>}
            </>
          )}
          {!d.online && <span>Последняя активность: {agoText(d.last_seen)}</span>}
        </div>
      </div>
    </li>
  );
}

export function Devices() {
  const devices = useApp((s) => s.devices);
  const me = useApp((s) => s.settings?.device_id);
  const loadDevices = useApp((s) => s.loadDevices);
  return (
    <Card title="Устройства" icon={<Cpu size={16} />} className="h-full min-h-0">
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <Loadable status={devices.status} error={devices.error} onRetry={() => void loadDevices()}>
          {devices.data.length === 0 ? (
            <EmptyState text="Пока нет подключённых устройств" />
          ) : (
            <ul className="flex flex-col gap-2.5">
              {devices.data.map((d) => <DeviceRow key={d.id} d={d} thisDevice={d.id === me} />)}
            </ul>
          )}
        </Loadable>
      </div>
    </Card>
  );
}
