// Preload-мост: в окно попадает только этот узкий API (contextIsolation, sandbox).
import { contextBridge, ipcRenderer } from "electron";

const api = {
  window: {
    minimize: (): Promise<void> => ipcRenderer.invoke("window:minimize"),
    toggleMaximize: (): Promise<boolean> => ipcRenderer.invoke("window:toggle-maximize"),
    close: (): Promise<void> => ipcRenderer.invoke("window:close"),
    isMaximized: (): Promise<boolean> => ipcRenderer.invoke("window:is-maximized"),
    onMaximized: (cb: (maximized: boolean) => void): (() => void) => {
      const h = (_e: unknown, v: boolean) => cb(v);
      ipcRenderer.on("window:maximized", h);
      return () => ipcRenderer.removeListener("window:maximized", h);
    },
  },
  version: (): Promise<string> => ipcRenderer.invoke("app:version"),
  layout: {
    get: (deviceId: string): Promise<Record<string, unknown> | null> => ipcRenderer.invoke("layout:get", deviceId),
    set: (deviceId: string, entry: Record<string, unknown>): Promise<boolean> => ipcRenderer.invoke("layout:set", deviceId, entry),
    exportFile: (json: string): Promise<boolean> => ipcRenderer.invoke("layout:export", json),
    importFile: (): Promise<string | null> => ipcRenderer.invoke("layout:import"),
  },
  widgets: {
    popout: (type: string, id: string): Promise<void> => ipcRenderer.invoke("widget:popout", type, id),
  },
  openLogs: (): Promise<string> => ipcRenderer.invoke("app:open-logs"),
  exportChat: (text: string): Promise<boolean> => ipcRenderer.invoke("chat:export", text),
  core: {
    connection: (): Promise<{ port: number; token: string } | null> => ipcRenderer.invoke("core:connection"),
    state: (): Promise<string | null> => ipcRenderer.invoke("core:state"),
    onState: (cb: (state: string) => void): (() => void) => {
      const h = (_e: unknown, s: string) => cb(s);
      ipcRenderer.on("core:state", h);
      return () => ipcRenderer.removeListener("core:state", h);
    },
    openLog: (): Promise<void> => ipcRenderer.invoke("core:open-log"),
    onTalk: (cb: () => void): (() => void) => {
      const h = () => cb();
      ipcRenderer.on("control:talk", h);
      return () => ipcRenderer.removeListener("control:talk", h);
    },
    setTalkHotkey: (combo: string): Promise<boolean> => ipcRenderer.invoke("talk:set-hotkey", combo),
    onPanic: (cb: () => void): (() => void) => {
      const h = () => cb();
      ipcRenderer.on("control:panic", h);
      return () => ipcRenderer.removeListener("control:panic", h);
    },
  },
  tray: {
    onAction: (cb: (id: string) => void): (() => void) => {
      const h = (_e: unknown, id: string) => cb(id);
      ipcRenderer.on("tray:action", h);
      return () => ipcRenderer.removeListener("tray:action", h);
    },
    setState: (state: { mic?: boolean; game?: boolean; busy?: boolean }): Promise<void> => ipcRenderer.invoke("tray:state", state),
  },
  autostart: {
    get: (): Promise<boolean> => ipcRenderer.invoke("autostart:get"),
    set: (enabled: boolean): Promise<boolean> => ipcRenderer.invoke("autostart:set", enabled),
  },
  capture: {
    sources: (): Promise<{ id: string; name: string; kind: "window" | "screen"; thumb: string | null; icon: string | null }[]> =>
      ipcRenderer.invoke("capture:sources"),
    blocklist: (): Promise<string[]> => ipcRenderer.invoke("capture:blocklist"),
    select: (id: string): Promise<boolean> => ipcRenderer.invoke("capture:select", id),
    openMini: (id: string, aspect: number): Promise<void> => ipcRenderer.invoke("capture:mini-open", id, aspect),
    closeMini: (): Promise<void> => ipcRenderer.invoke("capture:mini-close"),
    miniSelect: (): Promise<void> => ipcRenderer.invoke("capture:mini-select"),
    onMiniClosed: (cb: () => void): (() => void) => {
      const h = () => cb();
      ipcRenderer.on("capture:mini-closed", h);
      return () => ipcRenderer.removeListener("capture:mini-closed", h);
    },
  },
  displays: {
    list: (): Promise<unknown[]> => ipcRenderer.invoke("displays:list"),
    onChanged: (cb: () => void): (() => void) => {
      const h = () => cb();
      ipcRenderer.on("displays:changed", h);
      return () => ipcRenderer.removeListener("displays:changed", h);
    },
  },
  stage: {
    get: (): Promise<{ displayId: number | null; enabled: boolean; current: number }> => ipcRenderer.invoke("stage:get"),
    setDisplay: (id: number | null): Promise<unknown> => ipcRenderer.invoke("stage:set-display", id),
    setEnabled: (on: boolean): Promise<boolean> => ipcRenderer.invoke("stage:set-enabled", on),
    want: (on: boolean): Promise<void> => ipcRenderer.invoke("stage:want", on),
    display: (): Promise<unknown> => ipcRenderer.invoke("stage:display"),
    onDisplay: (cb: (d: unknown) => void): (() => void) => {
      const h = (_e: unknown, d: unknown) => cb(d);
      ipcRenderer.on("stage:display", h);
      return () => ipcRenderer.removeListener("stage:display", h);
    },
  },
  media: {
    openMini: (url: string): Promise<void> => ipcRenderer.invoke("media:mini-open", url),
    closeMini: (): Promise<void> => ipcRenderer.invoke("media:mini-close"),
    miniPreset: (preset: "S" | "M" | "L"): Promise<void> => ipcRenderer.invoke("media:mini-preset", preset),
    onMiniClosed: (cb: () => void): (() => void) => {
      const h = () => cb();
      ipcRenderer.on("media:mini-closed", h);
      return () => ipcRenderer.removeListener("media:mini-closed", h);
    },
    setProxy: (proxy: string): Promise<void> => ipcRenderer.invoke("media:proxy", proxy),
    chooseFolder: (): Promise<string | null> => ipcRenderer.invoke("media:choose-folder"),
  },
  orb: {
    toggle: (): Promise<boolean> => ipcRenderer.invoke("orb:toggle"),
    show: (): Promise<boolean> => ipcRenderer.invoke("orb:show"),
    hide: (): Promise<boolean> => ipcRenderer.invoke("orb:hide"),
    setAlwaysVisible: (on: boolean): Promise<boolean> => ipcRenderer.invoke("orb:set-always-visible", on),
    setGameMode: (on: boolean, opts?: { enabled?: boolean; position?: string }): Promise<{ gameMode: boolean; enabled: boolean; position: string }> =>
      ipcRenderer.invoke("orb:set-game-mode", on, opts),
    setSize: (preset: "S" | "M" | "L"): Promise<{ visible: boolean; size: "S" | "M" | "L"; side: "left" | "right" }> =>
      ipcRenderer.invoke("orb:set-size", preset),
    focusMain: (): Promise<void> => ipcRenderer.invoke("orb:focus-main"),
    getState: (): Promise<{ visible: boolean; size: "S" | "M" | "L"; side: "left" | "right" }> =>
      ipcRenderer.invoke("orb:state"),
    setExpanded: (expanded: boolean, extraWidth?: number, extraHeight?: number): Promise<"left" | "right"> =>
      ipcRenderer.invoke("orb:set-expanded", expanded, extraWidth, extraHeight),
    dragStart: (): void => ipcRenderer.send("orb:drag-start"),
    dragMove: (dx: number, dy: number): void => ipcRenderer.send("orb:drag-move", dx, dy),
    dragEnd: (): Promise<"left" | "right"> => ipcRenderer.invoke("orb:drag-end"),
    onState: (cb: (s: { visible: boolean; size: "S" | "M" | "L"; side: "left" | "right" }) => void): (() => void) => {
      const h = (_e: unknown, s: { visible: boolean; size: "S" | "M" | "L"; side: "left" | "right" }) => cb(s);
      ipcRenderer.on("orb:changed", h);
      return () => ipcRenderer.removeListener("orb:changed", h);
    },
  },
};

contextBridge.exposeInMainWorld("sakura", api);

export type SakuraBridge = typeof api;
