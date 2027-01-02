"""desktop.core.config_store — реактивный менеджер конфигурации с валидацией и Hot-Reload.

Объединяет настройки ui_settings.json и .env в единую точку изменения:
1. Валидирует тип, диапазон и допустимые значения ключа.
2. Атомарно сохраняет на диск (Settings.save() / envfile.set_secret()).
3. Синхронизирует атрибуты модуля desktop.core.config.
4. Немедленно публикует событие `config_changed` в EventBus и вызывает локальные подписки,
   чтобы модули переконфигурировались на лету без перезапуска ядра.
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from typing import Any, Callable

from desktop.core import config

log = logging.getLogger("sakura.config_store")


@dataclass(frozen=True)
class FieldSpec:
    section: str
    typ: type | tuple[type, ...]
    min_val: float | None = None
    max_val: float | None = None
    choices: tuple[Any, ...] | None = None
    config_attr: str | None = None


CONFIG_SCHEMA: dict[str, FieldSpec] = {
    # Аудио и голос
    "voice_volume": FieldSpec("audio", (int, float), min_val=0, max_val=200, config_attr="VOICE_VOLUME"),
    "cable_volume": FieldSpec("audio", (int, float), min_val=0, max_val=200, config_attr="CABLE_VOLUME"),
    "input_device": FieldSpec("audio", (str, int, type(None)), config_attr="AUDIO_INPUT_DEVICE"),
    "output_device": FieldSpec("audio", (str, int, type(None)), config_attr="AUDIO_OUTPUT_DEVICE"),
    "headphones_mode": FieldSpec("audio", bool, config_attr="HEADPHONES_MODE"),
    "audio_dsp_ns": FieldSpec("audio", bool),
    "audio_dsp_aec": FieldSpec("audio", bool),
    "mic_routing_mode": FieldSpec("audio", str, choices=("auto", "watch", "pc", "phone")),
    # STT / VAD / пробуждение
    "stt_model": FieldSpec(
        "stt",
        str,
        choices=("vosk", "v2_ctc", "v3_ctc", "v3_e2e_ctc", "multilingual_ctc", "v4_ctc", "v4_rnnt"),
    ),
    "stt_mode": FieldSpec("stt", str, choices=("vad_full", "streaming")),
    "stt_runtime": FieldSpec("stt", str, choices=("auto", "onnx_int8", "torch_cpu")),
    "stt_replacements": FieldSpec("stt", list),
    "wake_sensitivity": FieldSpec("stt", str, choices=("auto", "low", "normal", "high")),
    "wake_word_enabled": FieldSpec("stt", bool),
    "watch_gesture_enabled": FieldSpec("stt", bool),
    "watch_gesture_target": FieldSpec("stt", str),
    "hotkey_talk": FieldSpec("stt", str),
    # Игры
    "game_auto_activate": FieldSpec("games", bool),
    "game_proactive_enabled": FieldSpec("games", bool),
    "game_proactive_cooldown_s": FieldSpec("games", (int, float), min_val=120, max_val=3600),
    "game_hp_alerts": FieldSpec("games", bool),
    "game_orb_enabled": FieldSpec("games", bool),
    "game_orb_position": FieldSpec("games", str, choices=("top-center", "top-left", "top-right", "bottom-right")),
    "game_processes": FieldSpec("games", list),
    "game_not_processes": FieldSpec("games", list),
    "game_autoclip": FieldSpec("games", bool),
    "game_duck": FieldSpec("games", bool),
    "game_presence_default": FieldSpec("games", str),
    "game_presence": FieldSpec("games", dict),
    # Экран / зрение / управление
    "target_display": FieldSpec("display", (int, str, type(None))),
    "stage_enabled": FieldSpec("display", bool),
    "stage_subtitles_always": FieldSpec("display", bool),
    "computer_control_allowed": FieldSpec("security", bool),
    "vision_glance_allowed": FieldSpec("vision", bool),
    "vision_private": FieldSpec("vision", list),
    "music_accessibility": FieldSpec("media", bool),
    "music_volume": FieldSpec("media", (int, float), min_val=0.0, max_val=1.0),
    "music_muted": FieldSpec("media", bool),
    "music_shuffle": FieldSpec("media", bool),
    "music_repeat": FieldSpec("media", str, choices=("off", "all", "one")),
    "autostart": FieldSpec("system", bool),
    # Сетевые / .env
    "VPS_WS_URL": FieldSpec("network", str, config_attr="VPS_WS_URL"),
    "SERVER_TRANSPORT": FieldSpec("network", str, choices=("ws", "wss", "secure", ""), config_attr="SERVER_TRANSPORT"),
    "DEVICE_ID": FieldSpec("network", str, config_attr="DEVICE_ID"),
    "WS_TOKEN": FieldSpec("secrets", str, config_attr="WS_TOKEN"),
    "YANDEX_MUSIC_TOKEN": FieldSpec("secrets", str, config_attr="YANDEX_MUSIC_TOKEN"),
    "SAKURA_EXTENSION_ID": FieldSpec("extension", str),
    "BROWSER_UPLOAD_DIR": FieldSpec("extension", str, config_attr="BROWSER_UPLOAD_DIR"),
}


class ConfigValidationError(ValueError):
    """Ошибка валидации значения настройки."""


class ConfigStore:
    """Единый реактивный слой конфигурации поверх Settings + EventBus."""

    def __init__(self, settings, bus=None):
        self._settings = settings
        self._bus = bus
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[Callable[[str, Any, Any], None]]] = {}

    def subscribe(self, key_or_section: str, callback: Callable[[str, Any, Any], None]) -> Callable[[], None]:
        """Подписаться на ключ, секцию ('audio', 'stt', 'network', ...) или '*' (все изменения)."""
        with self._lock:
            self._subscribers.setdefault(key_or_section, []).append(callback)

        def _unsub():
            with self._lock:
                lst = self._subscribers.get(key_or_section)
                if lst and callback in lst:
                    lst.remove(callback)

        return _unsub

    def validate(self, key: str, value: Any) -> Any:
        spec = CONFIG_SCHEMA.get(key)
        if spec is None:
            return value
        # bool в Python — подкласс int, проверяем строго
        if spec.typ is bool:
            if type(value) is not bool:
                raise ConfigValidationError(f"{key}: ожидается логическое значение")
            return value
        if not isinstance(value, spec.typ):
            raise ConfigValidationError(f"{key}: неверный тип ({type(value).__name__})")
        if spec.min_val is not None and isinstance(value, (int, float)):
            if value < spec.min_val:
                value = spec.min_val
        if spec.max_val is not None and isinstance(value, (int, float)):
            if value > spec.max_val:
                value = spec.max_val
        if spec.choices is not None and value not in spec.choices:
            raise ConfigValidationError(f"{key}: недопустимое значение {value!r}")
        if key in ("voice_volume", "cable_volume"):
            value = int(round(float(value)))
        return value

    def get(self, key: str, default: Any = None) -> Any:
        return self._settings.items().get(key, default)

    def set(self, key: str, value: Any, *, persist_json: bool = True) -> tuple[Any, Any]:
        """Валидировать, атомарно сохранить и оповестить всех подписчиков. Возвращает (old, new)."""
        validated = self.validate(key, value)
        spec = CONFIG_SCHEMA.get(key)
        with self._lock:
            old = self._settings.items().get(key) if persist_json else getattr(config, spec.config_attr, None) if (spec and spec.config_attr) else os.environ.get(key)
            if persist_json:
                self._settings.set(key, validated)
                if hasattr(self._settings, "save"):
                    try:
                        self._settings.save()
                    except Exception as e:
                        log.warning("[config_store] ошибка атомарного сохранения %s: %s", key, e)
            if spec and spec.config_attr:
                setattr(config, spec.config_attr, validated)
        self._notify(key, spec.section if spec else "general", old, validated)
        return old, validated

    def notify_env_change(self, key: str, value: str) -> None:
        """Вызывается после атомарной записи в .env — синхронизирует config.*, os.environ и шину."""
        clean = str(value).strip()
        os.environ[key] = clean
        spec = CONFIG_SCHEMA.get(key)
        old = getattr(config, spec.config_attr, None) if (spec and spec.config_attr) else None
        if spec and spec.config_attr:
            setattr(config, spec.config_attr, clean)
        self._notify(key, spec.section if spec else "env", old, clean)

    def _notify(self, key: str, section: str, old: Any, new: Any) -> None:
        with self._lock:
            callbacks = (
                list(self._subscribers.get(key, ()))
                + list(self._subscribers.get(section, ()))
                + list(self._subscribers.get("*", ()))
            )
        for cb in callbacks:
            try:
                cb(key, old, new)
            except Exception as e:
                log.warning("[config_store] ошибка обработчика %s: %s", key, e)
        if self._bus is not None:
            try:
                self._bus.emit("config_changed", key=key, section=section, old=old, value=new)
            except Exception:
                pass
