"""Тесты срочного хотфикса игрового режима: анти-спам, стоп эксклюзивному спаму и ложным ХП."""
import numpy as np

from desktop.core.game_detect import GameInfo
from desktop.core.game_director import GameDirector
from desktop.core.game_hud.brain import GameHudDirector
from desktop.core.game_hud.types import GameState
from desktop.core.game_presence import SpeechGate
from desktop.core.gamesense import GameSenseDetector


def test_speech_gate_antispam_120s_and_10min_dedup():
    g = SpeechGate()
    # fullscreen_blocked запрещён навсегда
    assert g.should_speak("coop", "fullscreen_blocked", 1000.0) is False
    # low_hp заблокирован по умолчанию (allow_hp_alerts=False)
    assert g.should_speak("coop", "low_hp", 1000.0) is False

    # Первое важное событие проходит
    assert g.should_speak("reactions", "victory", 1000.0) is True
    # Другое событие через 60 с блокируется глобальным кулдауном 120 с
    assert g.should_speak("reactions", "ace", 1060.0) is False
    # Через 125 с другое событие проходит
    assert g.should_speak("reactions", "ace", 1125.0) is True
    # Повтор той же темы ("victory") через 200 с блокируется 10-минутным дедупликатором (600 с)
    assert g.should_speak("reactions", "victory", 1300.0) is False
    # Через 650 с повтор снова разрешён
    assert g.should_speak("reactions", "victory", 1700.0) is True


def test_hud_brain_rejects_black_frames_and_strips_false_hp():
    black = np.zeros((90, 160, 3), dtype=np.uint8)
    flat = np.full((90, 160, 3), 120, dtype=np.uint8)
    valid = np.random.default_rng(1).integers(0, 255, size=(90, 160, 3), dtype=np.uint8)

    assert GameHudDirector.is_valid_frame(black) is False
    assert GameHudDirector.is_valid_frame(flat) is False
    assert GameHudDirector.is_valid_frame(valid) is True

    events = []
    sent_states = []
    brain = GameHudDirector(
        on_event=lambda k, d: events.append((k, d)),
        on_state_update=lambda p: sent_states.append(p),
        is_hp_alerts_enabled=lambda: False,
        is_proactive_enabled=lambda: True,
    )
    st = GameState(game_id="test.exe", game_name="Test", source="hud", metrics={"hp": 0, "score": 5}, trends={"hp": "dropping_fast"})
    brain._check_triggers(st, 100.0)
    assert events == []  # low_hp и hurt НЕ сработали!

    brain._check_diff_broadcast(st, 200.0)
    assert len(sent_states) == 1
    # Нулевое hp=0 вычищено из контекста LLM!
    assert "hp" not in sent_states[0]["metrics"]
    assert sent_states[0]["metrics"]["score"] == 5


def test_gamesense_ignores_black_frame_and_disables_hp_by_default():
    ev_list = []
    det = GameSenseDetector(on_event=lambda e: ev_list.append(e))
    assert det.enable_hp_alerts is False
    black_bgra = bytes(160 * 90 * 4)
    assert det.feed_frame(black_bgra, 160, 90, timestamp=100.0) == []
    assert ev_list == []


def test_game_director_silent_by_default_and_no_exclusive_tts_spam(monkeypatch):
    sent = []
    emitted = []
    clock_t = [1000.0]

    class FakeSettings(dict):
        def get(self, k, d=None):
            return super().get(k, d)

        def set(self, k, v):
            self[k] = v

    game = GameInfo(key="elden.exe", name="ELDEN RING", exe="elden.exe", path=r"C:\Games\elden.exe", reason="test")
    d = GameDirector(
        emit=emitted.append,
        send_server=sent.append,
        settings=FakeSettings(),
        detect=lambda: (game, {"exe": "elden.exe", "title": "ELDEN RING", "fullscreen": True}),
        clock=lambda: clock_t[0],
    )
    # Подменяем exclusive_active() -> True
    from desktop.core import fullscreen
    monkeypatch.setattr(fullscreen, "exclusive_active", lambda: True)

    d.begin_session(game, {"exe": "elden.exe"})
    # 1) _check_exclusive НЕ отправил fullscreen_blocked в TTS/LLM и НЕ отправил notify
    assert not any(m.get("event") == "fullscreen_blocked" for m in sent)
    assert not any(e.get("type") == "notify" for e in emitted)
    assert any(e.get("type") == "fullscreen_hint" for e in emitted)

    # 2) Проактивные события НЕ шлются на сервер при game_proactive_enabled=False (дефолт)
    sent.clear()
    d.on_event("low_hp", "0% HP", source="hud")
    d.on_event("victory", "win", source="gsi")
    assert sent == []
