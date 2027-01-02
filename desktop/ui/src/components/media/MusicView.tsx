// Экран «Медиа → Музыка»: медиатека (Треки / Альбомы / Исполнители / Плейлисты,
// Яндекс.Музыка при MUSIC_YANDEX=1), поиск, сканирование, очередь с перетаскиванием.
import { GripVertical, ListMusic, ListPlus, Music2, RefreshCw, Search, X } from "lucide-react";
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { List, type RowComponentProps } from "react-window";

import { errorText } from "../../store";
import { useMediaClient, useMediaMeta, useMusic } from "../../media/MediaContext";
import { fmtTime, fromLibrary, type LibraryTrack, type Track } from "../../media/types";
import { EmptyState, ErrorState, Skeleton } from "../ui";
import { Cover } from "./Cover";
import { YandexView } from "./YandexView";

type View = "tracks" | "albums" | "artists" | "playlists" | "yandex";
type Filter = { album?: string; artist?: string; playlist?: number; title?: string } | null;

interface AlbumRow { album: string; album_artist: string; tracks: number; year: number | null; cover: string | null }
interface ArtistRow { artist: string; tracks: number; albums: number }
interface PlaylistRow { id: number | string; name: string; tracks: number }

const VIEWS: { id: View; label: string }[] = [
  { id: "tracks", label: "Треки" }, { id: "albums", label: "Альбомы" },
  { id: "artists", label: "Исполнители" }, { id: "playlists", label: "Плейлисты" },
];

interface TrackRowProps {
  tracks: Track[];
  currentId: Track["id"] | undefined;
  onPlay(i: number): void;
  onNext(t: Track): void;
}

function TrackRow({ index, style, tracks, currentId, onPlay, onNext }: RowComponentProps<TrackRowProps>) {
  const t = tracks[index]!;
  const active = t.id === currentId;
  return (
    <div style={style} onDoubleClick={() => onPlay(index)} role="row" aria-selected={active}
         className={"group grid grid-cols-[36px_1fr_1fr_1fr_56px_32px] items-center gap-3 rounded-xl px-3 text-sm transition-colors " +
           (active ? "border border-accent/25 bg-accent/[0.12] text-accent-light shadow-[0_0_14px_rgba(255,100,164,0.14)]" : "text-ink hover:bg-white/[0.05]")}>
      <button type="button" aria-label={`Играть ${t.title}`} onClick={() => onPlay(index)}
              className="flex items-center justify-center text-xs font-mono tabular-nums text-ink-dim group-hover:text-accent-light">
        {active ? (
          <span className="inline-flex h-3 items-end gap-[2px]" aria-hidden>
            <span className="eq-bar h-full w-[2px] rounded-full bg-accent-light" style={{ animationDelay: "0ms" }} />
            <span className="eq-bar h-full w-[2px] rounded-full bg-cyan-neural" style={{ animationDelay: "180ms" }} />
            <span className="eq-bar h-full w-[2px] rounded-full bg-purple-neural" style={{ animationDelay: "360ms" }} />
          </span>
        ) : (t.track_no ?? index + 1)}
      </button>
      <span className="truncate font-medium">{t.title}</span>
      <span className="truncate text-ink-dim">{t.artist}</span>
      <span className="truncate text-ink-dim">{t.album}</span>
      <span className="text-right font-mono text-xs tabular-nums text-ink-dim">{fmtTime(t.duration)}</span>
      <button type="button" aria-label="Играть следующим" title="Играть следующим" onClick={() => onNext(t)}
              className="opacity-0 transition-opacity hover:text-accent-light group-hover:opacity-100"><ListPlus size={15} /></button>
    </div>
  );
}

export function MusicView({ initialView = "tracks", initialQuery = "", initialYandex }: {
  initialView?: View; initialQuery?: string; initialYandex?: "playlists";
}) {
  const client = useMediaClient();
  const settings = useMediaMeta((s) => s.settings);
  const scan = useMediaMeta((s) => s.scan);
  const version = useMediaMeta((s) => s.libraryVersion);
  const playTracks = useMusic((s) => s.playTracks);
  const playNext = useMusic((s) => s.playNext);
  const currentId = useMusic((s) => s.current()?.id);
  // Со встроенной Яндекс.Музыкой виджет показывает только её, без локальной медиатеки.
  const yandexOnly = !!settings?.music_yandex;
  const [chosenView, setView] = useState<View>(initialView);
  const view: View = yandexOnly ? "yandex" : chosenView;
  const [q, setQ] = useState(initialQuery);
  const [filter, setFilter] = useState<Filter>(null);
  const [reload, setReload] = useState(0);
  // Результат привязан к ключу запроса: пока ключ не совпал — показываем загрузку
  // (без синхронного setState в эффекте).
  const reqKey = JSON.stringify({ view, q, filter, version, reload });
  const [res, setRes] = useState<{ key: string; rows?: unknown[]; error?: string } | null>(null);
  const rows = res?.key === reqKey ? (res.rows ?? null) : null;
  const error = res?.key === reqKey ? (res.error ?? null) : null;

  useEffect(() => {
    let alive = true;
    const load = async (): Promise<unknown[]> => {
      if (view === "yandex") return [];      // свой экран: YandexView
      if (filter?.playlist !== undefined) {
        const r = await client.call<{ items: LibraryTrack[] }>("media_playlist", { op: "tracks", id: filter.playlist });
        return r.items.map(fromLibrary);
      }
      if (view === "tracks" || filter) {
        const r = await client.call<{ items: LibraryTrack[] }>("media_library", {
          view: "tracks", q: q.trim() || undefined, album: filter?.album, artist: filter?.artist, limit: 50000 });
        return r.items.map(fromLibrary);
      }
      const r = await client.call<{ items: unknown[] }>("media_library", { view });
      return r.items;
    };
    load().then((r) => alive && setRes({ key: reqKey, rows: r ?? [] }))
      .catch((e) => alive && setRes({ key: reqKey, error: errorText(e) || String(e) }));
    return () => { alive = false; };
  }, [client, view, q, filter, version, reload, reqKey]);

  const showTracks = view === "tracks" || filter !== null;

  return (
    <div className="flex min-h-0 flex-1 gap-4">
      <section className="liquid-glass flex min-h-0 flex-1 flex-col rounded-panel">
        <header className="flex flex-wrap items-center gap-2 border-b border-white/[0.05] px-4 py-3">
          {!yandexOnly && VIEWS.map((v) => (
            <button key={v.id} type="button" onClick={() => { setView(v.id); setFilter(null); }}
                    aria-current={view === v.id && !filter ? "page" : undefined}
                    className={"rounded-xl px-3 py-1.5 text-xs font-medium transition-all " + (view === v.id && !filter ? "border border-accent/35 bg-accent/15 text-accent-light shadow-[0_0_12px_rgba(255,100,164,0.2)]" : "text-ink-dim hover:bg-white/[0.05] hover:text-ink")}>
              {v.label}
            </button>
          ))}
          {settings?.music_yandex && (
            <button type="button" onClick={() => { setView("yandex"); setFilter(null); }}
                    className={"flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium transition-all " + (view === "yandex" ? "border border-accent/35 bg-accent/15 text-accent-light" : "text-ink-dim hover:text-ink")}>
              Яндекс.Музыка
              <span className="rounded-full border border-white/[0.12] bg-white/[0.04] px-2 py-px text-[10px] text-ink-dim">{settings.yandex_note ?? "неофициальный доступ"}</span>
            </button>
          )}
          <div className="ml-auto flex items-center gap-2">
            <label className="liquid-input flex items-center gap-2 rounded-xl px-3 py-1.5">
              <Search size={14} className="text-ink-dim" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Поиск" aria-label="Поиск музыки"
                     className="w-44 bg-transparent text-xs text-ink outline-none placeholder:text-ink-dim focus-visible:shadow-none" />
            </label>
            {!yandexOnly && (
              <button type="button" title="Пересканировать папки" aria-label="Пересканировать папки"
                      onClick={() => void client.call("media_scan")}
                      className="liquid-pill grid h-8 w-8 place-items-center rounded-xl text-ink-dim hover:border-accent/40 hover:text-accent-light">
                <RefreshCw size={14} className={scan?.state === "running" ? "animate-spin" : ""} />
              </button>
            )}
          </div>
        </header>
        {!yandexOnly && scan?.state === "running" && (
          <div className="mx-4 mt-3 text-xs text-ink-dim" role="status">
            Сканирую: {scan.done ?? 0} из {scan.total ?? "?"}
            <div className="mt-1 h-1 rounded bg-white/5"><div className="h-1 rounded bg-accent" style={{ width: `${scan.total ? ((scan.done ?? 0) / scan.total) * 100 : 5}%` }} /></div>
          </div>
        )}
        {filter && (
          <div className="mx-4 mt-3 flex items-center gap-2 text-sm text-ink">
            {filter.title ?? filter.album ?? filter.artist}
            <button type="button" aria-label="Сбросить фильтр" onClick={() => setFilter(null)} className="text-ink-dim hover:text-ink"><X size={14} /></button>
          </div>
        )}

        <div className="mt-2 min-h-0 flex-1 px-2 pb-3">
          {view === "yandex" ? (
            <YandexView query={q} startOn={initialYandex} />
          ) : error ? (
            <ErrorState text={error} onRetry={() => setReload((x) => x + 1)} />
          ) : rows === null ? (
            <Skeleton lines={6} />
          ) : rows.length === 0 ? (
            <EmptyState text="Медиатека пуста. Добавьте папки с музыкой: Настройки → Медиа" />
          ) : showTracks ? (
            <List rowComponent={TrackRow} rowCount={rows.length} rowHeight={40} className="h-full"
                  rowProps={{ tracks: rows as Track[], currentId, onPlay: (i) => void playTracks(rows as Track[], i), onNext: playNext }} />
          ) : view === "albums" ? (
            <div className="grid h-full grid-cols-[repeat(auto-fill,minmax(150px,1fr))] content-start gap-3 overflow-y-auto p-2">
              {(rows as AlbumRow[]).map((a) => (
                <button key={`${a.album_artist}|${a.album}`} type="button" onClick={() => setFilter({ album: a.album, title: a.album })}
                        className="rounded-card p-2 text-left hover:bg-white/5">
                  <Cover src={a.cover} className="aspect-square h-auto w-full" />
                  <div className="mt-2 truncate text-sm text-ink">{a.album}</div>
                  <div className="truncate text-xs text-ink-dim">{a.album_artist}{a.year ? ` · ${a.year}` : ""}</div>
                </button>
              ))}
            </div>
          ) : (
            <ul className="h-full overflow-y-auto">
              {(rows as (ArtistRow | PlaylistRow)[]).map((r) => {
                const isPl = "id" in r;
                const label = isPl ? r.name : r.artist;
                const sub = isPl ? `${r.tracks} треков` : `${r.albums} альб. · ${r.tracks} треков`;
                return (
                  <li key={isPl ? String(r.id) : r.artist}>
                    <button type="button" onClick={() => setFilter(isPl ? { playlist: Number(r.id), title: r.name } : { artist: r.artist, title: r.artist })}
                            className="flex w-full items-center gap-3 rounded-card px-3 py-2 text-left hover:bg-white/5">
                      <span className="grid h-9 w-9 place-items-center rounded-card bg-accent-soft text-accent">
                        {isPl ? <ListMusic size={16} /> : <Music2 size={16} />}
                      </span>
                      <span className="min-w-0 flex-1"><span className="block truncate text-sm text-ink">{label}</span>
                        <span className="block text-xs text-ink-dim">{sub}</span></span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </section>
      <QueuePanel />
    </div>
  );
}

interface QueueRowProps {
  items: Track[];
  order: number[];
  activeIndex: number;
  onDragStart(i: number): void;
  onDropAt(i: number): void;
  onPlayAt(i: number): void;
  onRemove(i: number): void;
}

const QueueRowInner = memo(function QueueRowInner({
  index, items, order, activeIndex, onDragStart, onDropAt, onPlayAt, onRemove,
}: QueueRowProps & { index: number }) {
  const realIndex = order[index] ?? index;
  const t = items[realIndex];
  if (!t) return null;
  const active = realIndex === activeIndex;
  return (
    <div
      role="listitem"
      data-track-id={String(t.id)}
      draggable
      onDragStart={() => onDragStart(realIndex)}
      onDragOver={(e) => e.preventDefault()}
      onDrop={() => onDropAt(realIndex)}
      className={"group relative flex h-full min-w-0 items-center gap-2 rounded-xl px-2 py-1 text-sm transition-colors " +
        (active ? "border border-accent/30 bg-accent/[0.12] text-accent-light" : "border border-transparent text-ink hover:bg-white/[0.05]")}
    >
      <GripVertical size={14} className="shrink-0 cursor-grab text-ink-dim" aria-hidden="true" />
      <button
        type="button"
        onClick={() => onPlayAt(realIndex)}
        title={`${t.title} — ${t.artist}`}
        className="min-w-0 flex-1 text-left group-hover:pr-6"
        aria-label={`${t.title} — ${t.artist}`}
      >
        <span className="block truncate leading-tight">{t.title}</span>
        <span className="block truncate text-xs leading-tight text-ink-dim">{t.artist}</span>
      </button>
      <button
        type="button"
        aria-label="Убрать из очереди"
        onClick={() => onRemove(realIndex)}
        className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg bg-panel2/90 p-1 text-ink-dim opacity-0 transition-opacity hover:text-ink group-hover:opacity-100"
      >
        <X size={13} />
      </button>
    </div>
  );
});

function QueueRow({ style, ariaAttributes: _a, ...rest }: RowComponentProps<QueueRowProps>) {
  return (
    <div style={style} className="px-2 py-0.5">
      <QueueRowInner {...rest} />
    </div>
  );
}

const QueuePanel = memo(function QueuePanel() {
  const items = useMusic((s) => s.queue.items);
  const queueOrder = useMusic((s) => s.queue.order);
  const shuffle = useMusic((s) => s.queue.shuffle);
  const activeIndex = useMusic((s) => s.queue.index);
  const playAt = useMusic((s) => s.playAt);
  const move = useMusic((s) => s.move);
  const remove = useMusic((s) => s.remove);
  const dragRef = useRef<number | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [listHeight, setListHeight] = useState<number | null>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const update = (raw: number) => {
      const next = Math.floor(raw);
      if (next <= 0) return;
      setListHeight((prev) => (prev !== null && Math.abs(prev - next) < 2 ? prev : next));
    };
    update(el.clientHeight);
    const ro = new ResizeObserver((entries) => {
      const h = entries[0]?.contentRect.height;
      if (typeof h === "number") update(h);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [items.length]);

  const order = useMemo(
    () => (shuffle && queueOrder.length === items.length ? queueOrder : items.map((_, i) => i)),
    [shuffle, queueOrder, items],
  );

  const onDragStart = useCallback((i: number) => { dragRef.current = i; }, []);
  const onDropAt = useCallback((i: number) => {
    if (dragRef.current !== null) move(dragRef.current, i);
    dragRef.current = null;
  }, [move]);
  const onPlayAt = useCallback((i: number) => { void playAt(i); }, [playAt]);
  const onRemove = useCallback((i: number) => { remove(i); }, [remove]);

  const rowProps = useMemo<QueueRowProps>(() => ({
    items,
    order,
    activeIndex,
    onDragStart,
    onDropAt,
    onPlayAt,
    onRemove,
  }), [items, order, activeIndex, onDragStart, onDropAt, onPlayAt, onRemove]);

  return (
    <section className="liquid-glass flex min-h-0 w-[clamp(220px,20vw,300px)] shrink-0 flex-col rounded-panel" aria-label="Очередь">
      <header className="flex items-center justify-between border-b border-white/[0.05] px-4 py-3 text-xs font-semibold uppercase tracking-[0.14em] text-ink">
        <span>Очередь</span>
        <span className="font-mono font-normal tabular-nums text-ink-dim">
          {items.length ? `${items.length}` : ""}
        </span>
      </header>
      {items.length === 0 ? (
        <EmptyState text="Очередь пуста — выберите трек" />
      ) : (
        <div ref={wrapRef} role="list" className="min-h-0 flex-1 overflow-hidden py-1">
          <List
            rowComponent={QueueRow}
            rowCount={order.length}
            rowHeight={48}
            rowProps={rowProps}
            style={{ height: listHeight ?? "100%", width: "100%" }}
          />
        </div>
      )}
    </section>
  );
});
