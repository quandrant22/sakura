// Экран «Профиль» в системе Liquid Obsidian & Neural Sakura.
import { UserRound } from "lucide-react";
import { useEffect, useState } from "react";

import { Card, Skeleton } from "../components/ui";
import { useMediaClient } from "../media/MediaContext";
import { errorKind, errorText } from "../store";

export interface ProfileData {
  name: string; address_as: string; quiet_hours: string; voice: string; tone: string;
  notifications: { telegram?: boolean; sound?: boolean };
}

const input = "liquid-input rounded-xl px-3 py-2 text-sm text-ink outline-none";

export function Profile() {
  const client = useMediaClient();
  const [p, setP] = useState<ProfileData | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error" | "unsupported">("loading");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    let alive = true;
    client.server<{ profile: ProfileData }>({ type: "profile_get" }).then(
      (r) => { if (alive) { setP(r.profile); setState("ready"); } },
      (e: unknown) => {
        if (!alive) return;
        const kind = errorKind(e);
        setState(kind === "unsupported" ? "unsupported" : "error");
        setMsg(kind === "unsupported" ? "Сервер ещё не поддерживает «Профиль»" : errorText(e));
      },
    );
    return () => { alive = false; };
  }, [client]);

  const save = async () => {
    if (!p) return;
    try {
      const r = await client.server<{ profile: ProfileData }>({ type: "profile_set", ...p });
      setP(r.profile);
      setMsg("Сохранено");
    } catch (e) {
      setMsg(errorText(e));
    }
  };
  const field = (key: keyof ProfileData, label: string, hint: string) => (
    <label className="grid grid-cols-[220px_1fr] items-center gap-4 border-b border-white/[0.06] py-3.5">
      <span>
        <span className="block text-sm font-medium text-ink">{label}</span>
        <span className="text-xs text-ink-dim">{hint}</span>
      </span>
      <input value={String(p?.[key] ?? "")} onChange={(e) => setP((x) => (x ? { ...x, [key]: e.target.value } : x))}
             aria-label={label} className={input} />
    </label>
  );

  return (
    <Card title="Профиль" icon={<UserRound size={16} />} className="h-full min-h-0">
      <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-5 pt-2">
        {state === "loading" && <Skeleton lines={6} />}
        {state !== "ready" && state !== "loading" && (
          <div role="alert" className="liquid-subcard mt-2 rounded-2xl border-warn/35 p-4 text-sm text-warn">{msg}</div>
        )}
        {state === "ready" && p && (
          <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
            {field("name", "Как вас зовут", "Сакура обращается по имени")}
            {field("address_as", "Обращение", "«ты» или «вы»")}
            {field("quiet_hours", "Тихие часы", "Например 23:00-07:00: без голосовых уведомлений")}
            {field("voice", "Голос", "Голос озвучки на сервере")}
            {field("tone", "Тон", "calm, playful, formal")}
            <div className="grid grid-cols-[220px_1fr] items-center gap-4 py-4 text-sm text-ink">
              <span className="font-medium">Уведомления</span>
              <span className="flex gap-5">
                {(["telegram", "sound"] as const).map((k) => (
                  <label key={k} className="flex items-center gap-2.5 text-sm text-ink/90">
                    <input type="checkbox" checked={Boolean(p.notifications?.[k])}
                           onChange={(e) => setP({ ...p, notifications: { ...p.notifications, [k]: e.target.checked } })} />
                    {k === "telegram" ? "Telegram" : "Звук"}
                  </label>
                ))}
              </span>
            </div>
            <div className="mt-2 flex items-center gap-3">
              <button type="submit" className="rounded-xl bg-accent-grad px-5 py-2 text-sm font-medium text-white shadow-[0_0_20px_rgba(255,100,164,0.42)] transition-all hover:brightness-110 active:scale-95">
                Сохранить
              </button>
              {msg && <span role="status" className="text-xs text-accent-light">{msg}</span>}
            </div>
          </form>
        )}
      </div>
    </Card>
  );
}
