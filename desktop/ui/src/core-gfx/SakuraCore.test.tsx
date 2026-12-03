import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { SakuraCore } from "./SakuraCore";

// Ручной rAF и минимальный 2D-контекст для проверки частоты кадров и пауз в jsdom.
let queue: FrameRequestCallback[] = [];
let now = 0;
let hidden = false;
let reduced = false;
let clearCalls = 0;

function makeMockCtx(): CanvasRenderingContext2D {
  const grad = { addColorStop() {} };
  return {
    globalCompositeOperation: "source-over",
    globalAlpha: 1,
    imageSmoothingEnabled: true,
    imageSmoothingQuality: "high",
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
    setTransform() {},
    clearRect() { clearCalls += 1; },
    createRadialGradient: () => grad,
    createLinearGradient: () => grad,
    beginPath() {},
    closePath() {},
    arc() {},
    moveTo() {},
    lineTo() {},
    bezierCurveTo() {},
    fill() {},
    stroke() {},
    save() {},
    restore() {},
    drawImage() {},
  } as unknown as CanvasRenderingContext2D;
}

beforeEach(() => {
  queue = []; now = 0; hidden = false; reduced = false; clearCalls = 0;
  vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => { queue.push(cb); return queue.length; });
  vi.stubGlobal("cancelAnimationFrame", () => { queue = []; });
  vi.spyOn(performance, "now").mockImplementation(() => now);
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => makeMockCtx());
  Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
  window.matchMedia = ((q: string) => ({
    matches: reduced && q.includes("reduce"), addEventListener() {}, removeEventListener() {},
  })) as unknown as typeof window.matchMedia;
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

function frames(n: number, stepMs: number) {
  for (let i = 0; i < n; i++) {
    now += stepMs;
    const batch = queue; queue = [];
    batch.forEach((cb) => cb(now));
  }
}

test("3D Neural Orb рисует кадры на Canvas без перерисовки React", () => {
  const { container } = render(<SakuraCore state="thinking" level={() => 0.4} size={220} />);
  const canvas = container.querySelector("canvas");
  expect(canvas).toBeTruthy();
  expect(canvas?.getAttribute("aria-label")).toBe("Ядро: thinking");
  const before = clearCalls;
  act(() => frames(20, 16.7));
  expect(clearCalls).toBeGreaterThan(before);
});

test("idle — 30 fps: при rAF 60 кадр рисуется через раз", () => {
  render(<SakuraCore state="idle" level={() => 0} />);
  clearCalls = 0;
  act(() => frames(60, 1000 / 60));
  // На каждый кадр 1 clearRect основного холста + 2 в bloom = 3 вызова → ~30 кадров * 3 = ~90.
  expect(clearCalls / 3).toBeGreaterThanOrEqual(28);
  expect(clearCalls / 3).toBeLessThanOrEqual(32);
});

test("скрытое окно — цикл полностью остановлен, при показе возобновляется", () => {
  render(<SakuraCore state="speaking" level={() => 0.5} />);
  expect(queue.length).toBe(1);
  hidden = true;
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  expect(queue.length).toBe(0);
  hidden = false;
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
  expect(queue.length).toBe(1);
});

test("reduced motion — статичный кадр без цикла", () => {
  reduced = true;
  render(<SakuraCore state="thinking" level={() => 1} />);
  expect(queue.length).toBe(0);
  expect(clearCalls).toBeGreaterThan(0);
});
