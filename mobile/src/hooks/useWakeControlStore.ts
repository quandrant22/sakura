/**
 * Shared state for Wake Word engine ("Сакура"), watch gesture wake, and microphone arbitration.
 */

import { create } from 'zustand';

export type WakeStatus = 'off' | 'listening' | 'triggered' | 'unsupported' | 'denied' | 'error';

interface WakeControlState {
  wakeStatus: WakeStatus;
  micBusy: boolean;
  gestureWakeSeq: number;
  setWakeStatus: (status: WakeStatus) => void;
  setMicBusy: (busy: boolean) => void;
  requestGestureWake: () => void;
}

export const useWakeControlStore = create<WakeControlState>((set) => ({
  wakeStatus: 'off',
  micBusy: false,
  gestureWakeSeq: 0,
  setWakeStatus: (wakeStatus) => set({ wakeStatus }),
  setMicBusy: (micBusy) => set({ micBusy }),
  requestGestureWake: () => set((s) => ({ gestureWakeSeq: s.gestureWakeSeq + 1 })),
}));
