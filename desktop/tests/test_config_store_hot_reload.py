"""Тесты реактивного ConfigStore и Hot-Reload (Этап 3)."""
import asyncio
from types import SimpleNamespace

import pytest

from desktop.core import config
from desktop.core.config_store import ConfigStore, ConfigValidationError
from desktop.core.events import EventBus
from desktop.core.settings import Settings


def test_config_store_validation_and_events(tmp_path):
    bus = EventBus()
    events = []
    bus.subscribe(lambda name, payload: events.append({"type": name, **payload}))
    settings = Settings(str(tmp_path / "ui_settings.json"))
    store = ConfigStore(settings, bus)

    seen_audio = []
    seen_all = []
    store.subscribe("audio", lambda k, o, n: seen_audio.append((k, o, n)))
    store.subscribe("*", lambda k, o, n: seen_all.append((k, n)))

    # Диапазон громкости зажимается к [0, 200] и приводится к int
    old, new = store.set("voice_volume", 250)
    assert new == 200
    assert config.VOICE_VOLUME == 200
    assert seen_audio[-1] == ("voice_volume", old, 200)
    assert any(e.get("type") == "config_changed" and e.get("key") == "voice_volume" and e.get("value") == 200 for e in events)

    # Неверный тип для bool — ошибка валидации
    with pytest.raises(ConfigValidationError):
        store.set("headphones_mode", "yes")

    # Недопустимое значение для choices — ошибка валидации
    with pytest.raises(ConfigValidationError):
        store.set("stt_mode", "invalid_mode")

    # Корректная смена stt_mode
    _, mode = store.set("stt_mode", "streaming")
    assert mode == "streaming"
    assert settings.items()["stt_mode"] == "streaming"


def test_output_device_hot_swap_and_network_reconnect(tmp_path, monkeypatch):
    from desktop.core.service import CoreService

    switched = []
    reconnected = []

    fake_player = SimpleNamespace(switch_device=lambda dev: switched.append(dev))
    fake_hearing = SimpleNamespace(input_device="default", request_reopen=lambda: None)
    fake_agent = SimpleNamespace(
        player=fake_player,
        hearing=fake_hearing,
        reconnect_now=lambda reason="": reconnected.append(reason),
        watch_gesture_enabled=True,
        stt_replacements=[],
    )

    svc = CoreService(
        agent_factory=lambda bus, server_link=None: fake_agent,
        settings=Settings(str(tmp_path / "ui_settings.json")),
        media=False,
    )

    # 1) Смена output_device должна вызвать hot-swap player.switch_device без рестарта ядра
    asyncio.run(svc.cmd_settings_set({"key": "output_device", "value": 3}))
    # Подождём фоновый поток hot-swap (несколько мс)
    import time
    for _ in range(50):
        if switched:
            break
        time.sleep(0.01)
    assert switched == ["3"]
    assert config.AUDIO_OUTPUT_DEVICE == "3"

    # 2) Смена VPS_WS_URL в .env вызывает reconnect_now и restart_suggested=False
    env_file = tmp_path / ".env"
    env_file.write_text("VPS_WS_URL=ws://old\n", encoding="utf-8")
    monkeypatch.setenv("SAKURA_ENV_FILE", str(env_file))
    old_url = config.VPS_WS_URL
    try:
        res = asyncio.run(svc.cmd_config_set({"key": "VPS_WS_URL", "value": "wss://new.example/ws"}))
        assert res["restart_suggested"] is False
        assert res.get("hot_reloaded") is True
        assert config.VPS_WS_URL == "wss://new.example/ws"
        assert reconnected == ["hot_reload:VPS_WS_URL"]
    finally:
        config.VPS_WS_URL = old_url
