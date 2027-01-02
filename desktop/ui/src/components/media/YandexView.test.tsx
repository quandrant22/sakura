// @vitest-environment jsdom
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import type { CoreClient } from "../../api/client";
import { MediaProvider, useMusic } from "../../media/MediaContext";
import type { Track } from "../../media/types";
import { YandexView } from "./YandexView";

const TRACKS: Track[] = [
  { id: "ym:1", source: "yandex", title: "Track 1", artist: "Artist 1", album: "Alb 1", duration: 180, cover: null },
  { id: "ym:2", source: "yandex", title: "Track 2", artist: "Artist 2", album: "Alb 2", duration: 200, cover: null },
  { id: "ym:3", source: "yandex", title: "Track 3", artist: "Artist 3", album: "Alb 3", duration: 210, cover: null },
];

describe("YandexView TrackList stability (no flickering)", () => {
  test("строки не размонтируются при тиках прогресса трека и событиях media_yandex_sync", async () => {
    const listeners = new Set<(ev: Record<string, unknown>) => void>();
    const call = vi.fn(async (type: string, payload?: Record<string, unknown>) => {
      if (type === "media_settings") return { music_yandex: true, crossfade_s: 0, player_duck_pct: 25 };
      if (type === "media_yandex" && payload?.op === "liked") return { items: TRACKS };
      if (type === "media_yandex" && payload?.op === "playlist_of_day") return { playlist: null };
      if (type === "media_yandex" && payload?.op === "likes") return { ids: ["ym:1"] };
      if (type === "media_yandex" && payload?.op === "stream") return { src: "http://127.0.0.1/yandex/1" };
      return {};
    });

    const client = {
      call,
      onEvent: (cb: (ev: Record<string, unknown>) => void) => {
        listeners.add(cb);
        return () => listeners.delete(cb);
      },
    } as unknown as CoreClient;

    let setPos: ((p: number) => void) | null = null;
    function StoreProbe() {
      const seek = useMusic((s) => s.seek);
      setPos = seek;
      return null;
    }

    render(
      <div style={{ height: 500, width: 600 }}>
        <MediaProvider client={client}>
          <StoreProbe />
          <YandexView query="" />
        </MediaProvider>
      </div>,
    );

    // Открываем «Мне нравится»
    const likedBtns = await screen.findAllByRole("button", { name: /Мне нравится/i });
    fireEvent.click(likedBtns[0]!);

    const rowBtn = await screen.findByRole("button", { name: "Играть Track 1" });
    expect(rowBtn.isConnected).toBe(true);

    // 1) Частые тики прогресса воспроизведения НЕ размонтируют строку
    for (let sec = 1; sec <= 10; sec++) {
      act(() => { setPos?.(sec); });
    }
    expect(rowBtn.isConnected).toBe(true);
    expect(screen.getByRole("button", { name: "Играть Track 1" })).toBe(rowBtn);

    // 2) Фоновая синхронизация running → done (changed: false и changed: true с тем же списком)
    // НЕ показывает Skeleton и НЕ размонтирует DOM-узел строки
    const likedCallsBefore = call.mock.calls.filter((c) => c[0] === "media_yandex" && c[1]?.op === "liked").length;

    act(() => {
      listeners.forEach((cb) => cb({ type: "media_yandex_sync", scope: "liked", state: "running", loaded: 2, total: 3 }));
    });
    expect(rowBtn.isConnected).toBe(true);

    act(() => {
      listeners.forEach((cb) => cb({ type: "media_yandex_sync", scope: "liked", state: "done", total: 3, changed: false }));
    });
    expect(rowBtn.isConnected).toBe(true);
    // При changed: false вообще не делает повторный запрос liked
    const likedCallsAfterNoChange = call.mock.calls.filter((c) => c[0] === "media_yandex" && c[1]?.op === "liked").length;
    expect(likedCallsAfterNoChange).toBe(likedCallsBefore);

    await act(async () => {
      listeners.forEach((cb) => cb({ type: "media_yandex_sync", scope: "liked", state: "done", total: 3, changed: true }));
      await Promise.resolve();
    });
    expect(rowBtn.isConnected).toBe(true);
    expect(screen.getByRole("button", { name: "Играть Track 1" })).toBe(rowBtn);

    // 3) Клик по треку работает стабильно
    fireEvent.click(rowBtn);
    await act(async () => { await Promise.resolve(); });
    expect(call).toHaveBeenCalledWith("media_yandex", { op: "stream", id: "ym:1" });
  });
});
