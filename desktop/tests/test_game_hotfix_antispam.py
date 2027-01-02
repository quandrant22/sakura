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


def test_alttab_5_cycles_keeps_same_pid_session_and_zero_llm_triggers():
    """5 циклов Alt-Tab (Palworld -> Chrome -> Palworld -> Sakura -> Palworld ...) при живом PID:
    0 новых game_session_start, 0 отправок на LLM/TTS, сессия сохраняется та же."""
    sent = []
    emitted = []
    clock_t = [1000.0]
    pid_alive = [True]

    class FakeSettings(dict):
        def get(self, k, d=None):
            return super().get(k, d)

        def set(self, k, v):
            self[k] = v

    palworld = GameInfo(
        key="palworld-win64-shipping.exe",
        name="Palworld",
        exe="Palworld-Win64-Shipping.exe",
        path=r"C:\Steam\steamapps\common\Palworld\Palworld-Win64-Shipping.exe",
        reason="test",
    )
    palworld_fg = {"exe": "Palworld-Win64-Shipping.exe", "title": "Palworld", "pid": 4242, "fullscreen": True}
    chrome_fg = {"exe": "chrome.exe", "title": "Chrome", "pid": 1111, "fullscreen": False}
    sakura_fg = {"exe": "sakura.exe", "title": "Sakura", "pid": 2222, "fullscreen": False}

    state = {"current": (palworld, palworld_fg)}
    d = GameDirector(
        emit=emitted.append,
        send_server=sent.append,
        settings=FakeSettings({"game_auto_activate": True, "game_proactive_enabled": False}),
        detect=lambda: state["current"],
        clock=lambda: clock_t[0],
        is_pid_alive=lambda pid, exe: pid == 4242 and pid_alive[0],
    )

    # Старт игры
    d.tick()
    assert d.session is not None
    initial_session = d.session
    assert initial_session.pid == 4242
    starts = [m for m in sent if m.get("type") == "game_session_start"]
    assert len(starts) == 1
    assert starts[0]["speak"] is False
    assert starts[0]["proactive_enabled"] is False
    assert starts[0]["pid"] == 4242

    # 5 циклов Alt-Tab с долгими паузами > GRACE_S (180 с каждый раз!)
    away_windows = [chrome_fg, sakura_fg, chrome_fg, sakura_fg, chrome_fg]
    for away in away_windows:
        # Ушли по Alt-Tab
        state["current"] = (None, away)
        clock_t[0] += 5.0
        d.tick()
        assert d.session is initial_session
        assert d.session.focused is False

        # Прошло 180 с (> GRACE_S = 90 с), но PID игры жив -> сессия НЕ закрывается!
        clock_t[0] += 180.0
        d.tick()
        assert d.session is initial_session

        # Вернулись по Alt-Tab в Palworld
        state["current"] = (palworld, palworld_fg)
        clock_t[0] += 5.0
        d.tick()
        assert d.session is initial_session
        assert d.session.focused is True

    # За все 5 циклов Alt-Tab: 0 новых game_session_start, 0 game_session_end, 0 game_event!
    assert len([m for m in sent if m.get("type") == "game_session_start"]) == 1
    assert len([m for m in sent if m.get("type") == "game_session_end"]) == 0
    assert len([m for m in sent if m.get("type") == "game_event"]) == 0

    # Теперь процесс игры реально закрылся (PID мёртв) -> сессия корректно завершается
    pid_alive[0] = False
    state["current"] = (None, chrome_fg)
    clock_t[0] += 5.0
    d.tick()
    assert d.session is None
    ends = [m for m in sent if m.get("type") == "game_session_end"]
    assert len(ends) == 1
    assert ends[0]["speak"] is False
    assert ends[0]["proactive_enabled"] is False


def test_server_game_handlers_respect_proactive_false_and_pid_dedup(monkeypatch):
    """Серверные обработчики game_session_start / game_event / game_session_end:
    - тишина при proactive_enabled=False;
    - приветствие максимум 1 раз на PID даже при proactive_enabled=True;
    - fullscreen_blocked никогда не озвучивается."""
    import asyncio
    from modules import game_sessions as gs
    from sakura_core import ws_protocol

    spawned = []
    monkeypatch.setattr(ws_protocol, "spawn", lambda coro, name="": (spawned.append(name), coro.close()))
    gs._greeted_pids.clear()
    gs._last_spoken.clear()

    async def _run():
        # 1) proactive_enabled=False -> 0 вызовов _say_game на start / event / end
        await ws_protocol.handle_game_session_start(
            None,
            {"device_id": "pc", "game": "Palworld", "game_key": "palworld.exe", "level": "reactions",
             "pid": 9001, "proactive_enabled": False, "speak": False},
            {},
        )
        await ws_protocol.handle_game_event(
            None,
            {"device_id": "pc", "game": "Palworld", "level": "reactions", "event": "victory",
             "proactive_enabled": False},
            {},
        )
        await ws_protocol.handle_game_event(
            None,
            {"device_id": "pc", "game": "Palworld", "level": "reactions", "event": "fullscreen_blocked",
             "say": "Переключи на оконный режим"},
            {},
        )
        await ws_protocol.handle_game_session_end(
            None,
            {"device_id": "pc", "game": "Palworld", "game_key": "palworld.exe", "level": "reactions",
             "minutes": 25, "proactive_enabled": False, "speak": False},
            {},
        )
        assert spawned == []

        # 2) proactive_enabled=True + speak=True -> максимум 1 приветствие на весь жизненный цикл PID
        await ws_protocol.handle_game_session_start(
            None,
            {"device_id": "pc", "game": "Palworld", "game_key": "palworld.exe", "level": "reactions",
             "pid": 9002, "proactive_enabled": True, "speak": True},
            {},
        )
        await ws_protocol.handle_game_session_start(
            None,
            {"device_id": "pc", "game": "Palworld", "game_key": "palworld.exe", "level": "reactions",
             "pid": 9002, "proactive_enabled": True, "speak": True},
            {},
        )
        assert spawned == ["game_start_say"]

    asyncio.run(_run())
