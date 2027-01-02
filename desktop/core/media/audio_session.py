"""desktop.core.media.audio_session — приоритеты звука и приглушение встроенных плееров.

Приоритеты: речь (speaking) > слушание (listening) > видео > музыка.
- Пока Сакура слушает или говорит — видео и музыка приглушаются до PLAYER_DUCK_PCT
  (по умолчанию 30 %) за 150 мс; после — возврат к 100 % за 600 мс.
- Играет видео — музыка приглушается (видео важнее).
- «стоп» ставит на паузу все встроенные плееры.
- Встроенный watchdog гарантирует возврат громкости к 100 %, если состояние голоса
  зависло в listening/speaking (например, обрыв TTS/WS).
"""
import logging
import os
import threading
from collections.abc import Callable

log = logging.getLogger("sakura.media.audio_session")

ATTACK_MS = 150
RELEASE_MS = 600
VOICE_DUCK_STATES = frozenset({"listening", "speaking"})
PLAYERS = ("video", "music")
DEFAULT_DUCK_WATCHDOG_S = 60.0


class AudioSession:
    def __init__(self, duck_pct: int = 30, emit: Callable[[dict], None] | None = None,
                 watchdog_s: float = DEFAULT_DUCK_WATCHDOG_S):
        self.duck = max(0, min(100, int(duck_pct))) / 100.0
        self._emit = emit or (lambda ev: None)
        self._watchdog_s = max(0.0, float(watchdog_s))
        self._watchdog_timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self.voice = "idle"
        self.playing = {"video": False, "music": False}
        self._gains = {"video": 1.0, "music": 1.0}
        self._windows_ducker = None
        if os.name == "nt":
            try:
                from desktop.core.platform.windows_ducking import WindowsAudioDucker
                self._windows_ducker = WindowsAudioDucker()
            except Exception as e:
                log.debug(f"[audio_session] WindowsAudioDucker не загружен: {e}")

    @property
    def gains(self) -> dict:
        return dict(self._gains)

    def targets(self) -> dict:
        voice_active = self.voice in VOICE_DUCK_STATES
        video = self.duck if voice_active else 1.0
        music = self.duck if (voice_active or self.playing["video"]) else 1.0
        return {"video": video, "music": music}

    def _cancel_watchdog_locked(self):
        if self._watchdog_timer is not None:
            self._watchdog_timer.cancel()
            self._watchdog_timer = None

    def _arm_watchdog_locked(self):
        self._cancel_watchdog_locked()
        if self._watchdog_s <= 0 or self.voice not in VOICE_DUCK_STATES:
            return
        t = threading.Timer(self._watchdog_s, self._on_watchdog_expired)
        t.daemon = True
        self._watchdog_timer = t
        t.start()

    def _on_watchdog_expired(self):
        log.warning("[audio_session] ducking watchdog сработал (voice=%s) — принудительный возврат громкости",
                    self.voice)
        self.set_voice_state("idle")

    def _update(self):
        new = self.targets()
        if new == self._gains:
            return
        lowering = any(new[p] < self._gains[p] for p in PLAYERS)
        self._gains = new
        self._emit({"type": "audio_duck", "gains": dict(new), "ramp_ms": ATTACK_MS if lowering else RELEASE_MS})

    def set_voice_state(self, state: str):
        """Состояние ядра: idle | listening | thinking | speaking."""
        try:
            with self._lock:
                self.voice = state
                if state in VOICE_DUCK_STATES:
                    self._arm_watchdog_locked()
                else:
                    self._cancel_watchdog_locked()
            self._update()
        finally:
            if self._windows_ducker is not None:
                try:
                    self._windows_ducker.set_voice_state(state)
                except Exception:
                    pass

    def set_playing(self, player: str, playing: bool):
        if player in self.playing:
            self.playing[player] = bool(playing)
            self._update()

    def set_duck_pct(self, pct: int):
        self.duck = max(0, min(100, int(pct))) / 100.0
        self._update()

    def stop_all(self):
        """Голосовое «стоп»: снятие ducking и пауза всех встроенных плееров."""
        try:
            self.set_voice_state("idle")
        finally:
            self._emit({"type": "media_command", "player": "all", "cmd": "pause"})

    def close(self):
        with self._lock:
            self._cancel_watchdog_locked()
        if self._windows_ducker is not None:
            try:
                self._windows_ducker.restore_all_sync()
            except Exception:
                pass
