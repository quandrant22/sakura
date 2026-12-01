import * as Battery from 'expo-battery';
import { AppState, Platform } from 'react-native';
import { sakuraClient } from '../api/client';
import { useWakeControlStore } from '../hooks/useWakeControlStore';
import { useConnectionStore } from '../stores/useConnectionStore';
import { useDevicesStore } from '../stores/useDevicesStore';
import { usePhoneSettingsStore } from '../stores/usePhoneSettingsStore';
import {
  addNfcTapListener,
  addWatchRequestListener,
  addWatchTelemetryListener,
  disableSakuraNfcReader,
  enableSakuraNfcReader,
  sendWatchReply,
  sendWatchTelemetry,
  startWatchBackgroundService,
  stopWatchBackgroundService,
} from '../../modules/sakura-wake';
import { getDeviceTelemetry } from './telemetry';

let started = false;
let interval: ReturnType<typeof setInterval> | null = null;
let unsubscribeRequest: { remove: () => void } | null = null;
let unsubscribeChat: (() => void) | null = null;
let unsubscribeTelemetry: { remove: () => void } | null = null;
let unsubscribeNfc: { remove: () => void } | null = null;
let unsubscribeAppState: { remove: () => void } | null = null;
let unsubscribeStatus: (() => void) | null = null;
let unsubscribeConnection: (() => void) | null = null;
let unsubscribeDevices: (() => void) | null = null;
let unsubscribeSettings: (() => void) | null = null;
let unsubscribeBatteryLevel: { remove: () => void } | null = null;
let unsubscribeBatteryState: { remove: () => void } | null = null;
let coreState = 'idle';
let lastJson = '';
let pendingJson = '';

function statusText(state: string, vpsOnline: boolean) {
  switch (state) {
    case 'listening': return 'SAKURA · LISTENING';
    case 'thinking': return 'SAKURA · THINKING';
    case 'speaking': return 'SAKURA · SPEAKING';
    case 'alert': return 'SAKURA · ALERT';
    default: return vpsOnline ? 'SAKURA · ONLINE' : 'SAKURA · STANDBY';
  }
}

function pickPrimaryPc(devices: ReturnType<typeof useDevicesStore.getState>['devices']) {
  return (
    devices.find((item) => item.id === 'pc') ||
    devices.find((item) => item.kind === 'pc' && item.online) ||
    devices.find((item) => item.kind === 'pc')
  );
}

function resolveGestureDesktopTarget(
  devices: ReturnType<typeof useDevicesStore.getState>['devices'],
  target: string
): 'pc' | 'mostech' | 'laptop' | null {
  if (target === 'pc' || target === 'mostech') {
    const dev = devices.find((item) => item.id === target);
    return dev?.online ? target : null;
  }
  const order = ['pc', 'mostech', 'laptop'] as const;
  for (const id of order) {
    if (devices.find((item) => item.id === id && item.online)) {
      return id;
    }
  }
  const anyOnlinePc = devices.find((item) => item.kind === 'pc' && item.online);
  return anyOnlinePc ? (anyOnlinePc.id as 'pc' | 'mostech' | 'laptop') : null;
}

async function snapshot() {
  const devices = useDevicesStore.getState().devices;
  const pc = pickPrimaryPc(devices);
  const mostech = devices.find((item) => item.id === 'mostech');
  const laptop = devices.find((item) => item.id === 'laptop');
  const phone = devices.find((item) => item.kind === 'phone');
  const watch = devices.find((item) => item.id === 'watch' || item.kind === 'other');
  const link = useConnectionStore.getState().linkInfo;
  const phoneTelemetry = await getDeviceTelemetry();
  const vpsOnline = link.state === 'connected';
  const vpsPing = vpsOnline ? sakuraClient.getLatencyMs() : null;

  return {
    a34: 'ON',
    a34Battery: phoneTelemetry.battery ?? phone?.stats?.battery ?? null,
    state: coreState,
    statusText: statusText(coreState, vpsOnline),
    link: link.state,
    vps: vpsOnline ? 'ON' : 'OFF',
    vpsPing,
    vpsInfo: {
      online: vpsOnline,
      ping: vpsPing,
      gemini: vpsOnline ? 'ready' : 'offline',
    },
    pc: pc
      ? {
          id: pc.id,
          online: pc.online,
          cpu: pc.stats?.cpu ?? null,
          ram: pc.stats?.ram ?? null,
          gpu: pc.stats?.gpu ?? null,
          gpuTemp: pc.stats?.gpu_temp ?? null,
          temp: pc.stats?.temperature ?? null,
          networkRx: pc.stats?.network_rx ?? null,
          networkTx: pc.stats?.network_tx ?? null,
        }
      : { id: 'pc', online: false, cpu: null, ram: null, gpu: null, gpuTemp: null, temp: null },
    pcCpu: pc?.stats?.cpu ?? null,
    pcTemp: pc?.stats?.temperature ?? null,
    mostech: mostech
      ? {
          online: mostech.online,
          cpu: mostech.stats?.cpu ?? null,
          ram: mostech.stats?.ram ?? null,
          gpu: mostech.stats?.gpu ?? null,
          gpuTemp: mostech.stats?.gpu_temp ?? null,
          temp: mostech.stats?.temperature ?? null,
          battery: mostech.stats?.battery ?? null,
        }
      : { online: false, cpu: null, ram: null, gpu: null, gpuTemp: null, temp: null, battery: null },
    mostechOnline: Boolean(mostech?.online),
    mostechCpu: mostech?.stats?.cpu ?? null,
    mostechTemp: mostech?.stats?.temperature ?? null,
    laptop: laptop
      ? {
          online: laptop.online,
          cpu: laptop.stats?.cpu ?? null,
          temp: laptop.stats?.temperature ?? null,
          battery: laptop.stats?.battery ?? null,
        }
      : { online: false, cpu: null, temp: null, battery: null },
    phone: phone
      ? {
          battery: phoneTelemetry.battery ?? phone.stats?.battery ?? null,
          charging: phoneTelemetry.charging ?? phone.stats?.charging ?? null,
          link: 'online',
        }
      : {
          battery: phoneTelemetry.battery ?? null,
          charging: phoneTelemetry.charging ?? null,
          link: 'online',
        },
    watch: watch
      ? {
          battery: watch.stats?.battery ?? null,
          heartRate: watch.stats?.heart_rate ?? null,
          steps: watch.stats?.steps ?? null,
        }
      : { battery: null, heartRate: null, steps: null },
  };
}

async function push(force = false) {
  let json = '';
  try {
    const data = await snapshot();
    json = JSON.stringify(data);
    if (json === pendingJson || (!force && json === lastJson)) return;
    pendingJson = json;
    const sent = await sendWatchTelemetry(data);
    if (!sent) {
      console.warn('[SakuraWatch] Native telemetry bridge is unavailable');
      return;
    }
    lastJson = json;
    console.info('[SakuraWatch] Clan telemetry published', {
      a34: data.a34,
      vps: data.vps,
      pc: data.pc.online ? 'ON' : 'OFF',
      mostech: data.mostech.online ? 'ON' : 'OFF',
    });
  } catch (error: unknown) {
    console.error('[SakuraWatch] Failed to publish telemetry', error);
  } finally {
    if (pendingJson === json) pendingJson = '';
  }
}

async function handleGestureWake(request: Record<string, unknown>) {
  const settings = usePhoneSettingsStore.getState();
  if (!settings.watch_gesture_enabled) {
    console.info('[SakuraWatch] Watch gesture_wake ignored (watch_gesture_enabled=false)');
    return;
  }
  const target = settings.watch_gesture_target || 'auto';
  const devices = useDevicesStore.getState().devices;
  const resolvedDesktop =
    target === 'phone' ? null : resolveGestureDesktopTarget(devices, target);
  const routeToDesktop =
    target === 'pc' ||
    target === 'mostech' ||
    (target === 'auto' && resolvedDesktop !== null);
  const desktopDeviceId =
    target === 'mostech'
      ? 'mostech'
      : target === 'pc'
      ? 'pc'
      : resolvedDesktop || 'pc';

  console.info('[SakuraWatch] Handling gesture_wake', {
    source: request.source || 'watch',
    target,
    resolvedDesktop,
    routeToDesktop,
    desktopDeviceId,
  });

  if (routeToDesktop) {
    try {
      await sakuraClient.sendRemoteCommand(
        desktopDeviceId,
        'voice.listen_now',
        'watch_gesture',
        true
      );
      coreState = 'listening';
      void push(true);
      return;
    } catch (error: unknown) {
      console.warn('[SakuraWatch] Failed to route gesture_wake to desktop', error);
      if (target === 'pc' || target === 'mostech') return;
    }
  }

  useWakeControlStore.getState().requestGestureWake();
  coreState = 'listening';
  void push(true);
}

function syncNfcReaderState() {
  if (Platform.OS !== 'android') return;
  const enabled = usePhoneSettingsStore.getState().watchNfcReaderEnabled;
  if (enabled && AppState.currentState === 'active') {
    enableSakuraNfcReader();
  } else {
    disableSakuraNfcReader();
  }
}

export function startWatchBridge() {
  if (started) {
    void push(true);
    return;
  }
  started = true;

  if (Platform.OS === 'android') {
    startWatchBackgroundService();
  }

  useDevicesStore.getState().bindEvents();
  void usePhoneSettingsStore.getState().load();
  void useConnectionStore.getState().init().catch((error: unknown) => {
    console.error('[SakuraWatch] Failed to initialize VPS connection', error);
  });

  unsubscribeRequest = addWatchRequestListener((event) => {
    try {
      const request = JSON.parse(event.json);
      if (request.type === 'sync' || request.kind === 'sync') {
        console.info('[SakuraWatch] Watch requested telemetry sync');
        void push(true);
        return;
      }
      if (request.type === 'gesture_wake') {
        void handleGestureWake(request);
        return;
      }
      coreState = 'thinking';
      void push();
      if (request.kind === 'text' && typeof request.text === 'string') {
        void sakuraClient.sendVoiceCommand(request.text, 'text', true).catch((error: unknown) => {
          console.error('[SakuraWatch] Failed to send text request', error);
        });
      }
      if (request.kind === 'audio' && typeof request.audio === 'string') {
        void sakuraClient.sendVoiceAudio(request.audio, request.mime || 'audio/mp4', true).catch((error: unknown) => {
          console.error('[SakuraWatch] Failed to send audio request', error);
        });
      }
    } catch (error) {
      console.error('[SakuraWatch] Invalid request from watch', error);
    }
  });

  unsubscribeTelemetry = addWatchTelemetryListener((event) => {
    try {
      const data = JSON.parse(event.json);
      useDevicesStore.getState().updateDevice({
        id: 'watch',
        name: 'Galaxy Watch 4',
        kind: 'other',
        online: true,
        last_seen: Date.now(),
        focus: false,
        stats: {
          battery: data.battery ?? null,
          heart_rate: data.heartRate ?? null,
          steps: data.steps ?? null,
        },
      });
    } catch (error) {
      console.error('[SakuraWatch] Invalid telemetry from watch', error);
    }
  });

  unsubscribeNfc = addNfcTapListener((event) => {
    console.info('[SakuraNFC] Watch HCE tap received', event);
    void push(true);
    if (usePhoneSettingsStore.getState().watch_gesture_enabled) {
      void handleGestureWake({ type: 'gesture_wake', source: 'watch_nfc' });
    }
  });

  unsubscribeAppState = AppState.addEventListener('change', () => {
    syncNfcReaderState();
  });

  unsubscribeSettings = usePhoneSettingsStore.subscribe((state, previous) => {
    if (state.watchNfcReaderEnabled !== previous.watchNfcReaderEnabled) {
      syncNfcReaderState();
    }
  });
  syncNfcReaderState();

  unsubscribeChat = sakuraClient.on('chat_message', (payload) => {
    const message = payload?.message;
    if (message?.role === 'assistant' && typeof message.text === 'string') {
      coreState = 'speaking';
      void push();
      void sendWatchReply(message.text.slice(0, 600)).catch((error: unknown) => {
        console.error('[SakuraWatch] Failed to send reply', error);
      });
    }
  });

  unsubscribeStatus = sakuraClient.on('status', (payload) => {
    const mode = String(payload?.mode || payload?.tone || '').toLowerCase();
    coreState = mode.includes('think') ? 'thinking'
      : mode.includes('listen') ? 'listening'
      : mode.includes('speak') ? 'speaking'
      : mode.includes('alert') ? 'alert'
      : 'idle';
    void push();
  });

  unsubscribeConnection = useConnectionStore.subscribe((state, previous) => {
    if (
      state.linkInfo.state !== previous.linkInfo.state ||
      state.linkInfo.secure !== previous.linkInfo.secure
    ) {
      void push(true);
    }
  });
  unsubscribeDevices = useDevicesStore.subscribe((state, previous) => {
    if (state.devices !== previous.devices) void push();
  });
  unsubscribeBatteryLevel = Battery.addBatteryLevelListener(() => void push());
  unsubscribeBatteryState = Battery.addBatteryStateListener(() => void push());

  interval = setInterval(() => void push(), 25_000);
  void push(true);
}

export function stopWatchBridge() {
  if (interval) clearInterval(interval);
  interval = null;
  unsubscribeRequest?.remove();
  unsubscribeRequest = null;
  unsubscribeTelemetry?.remove();
  unsubscribeTelemetry = null;
  unsubscribeNfc?.remove();
  unsubscribeNfc = null;
  unsubscribeAppState?.remove();
  unsubscribeAppState = null;
  unsubscribeSettings?.();
  unsubscribeSettings = null;
  unsubscribeChat?.();
  unsubscribeChat = null;
  unsubscribeStatus?.();
  unsubscribeStatus = null;
  unsubscribeConnection?.();
  unsubscribeConnection = null;
  unsubscribeDevices?.();
  unsubscribeDevices = null;
  unsubscribeBatteryLevel?.remove();
  unsubscribeBatteryLevel = null;
  unsubscribeBatteryState?.remove();
  unsubscribeBatteryState = null;
  if (Platform.OS === 'android') {
    disableSakuraNfcReader();
    stopWatchBackgroundService();
  }
  started = false;
}
