from __future__ import annotations

from sakura_core.context_envelope import format_context_block, normalize_envelope


def test_normalize_envelope_defaults_and_preserves_fields():
    raw = {
        "input": {
            "text_or_audio": "поставь паузу",
            "is_audio": False,
            "origin_device": "watch",
            "trigger_type": "pinch_gesture",
            "preferred_reply_device": "pc",
        },
        "user_state": {
            "heart_rate_bpm": 78,
            "activity_state": "still",
            "steps_today": 6420,
            "local_time": "2026-12-03T00:15:00",
        },
        "environment": {
            "pc_online": True,
            "pc_presence": "AT_DESK",
            "pc_idle_seconds": 12,
            "pc_active_window": "Visual Studio Code",
            "pc_media_playing": True,
            "phone_battery": 88,
            "watch_battery": 74,
            "headphones_connected": False,
        },
    }
    norm = normalize_envelope(raw)
    assert norm["input"]["origin_device"] == "watch"
    assert norm["input"]["trigger_type"] == "pinch_gesture"
    assert norm["input"]["preferred_reply_device"] == "pc"
    assert norm["user_state"]["heart_rate_bpm"] == 78
    assert norm["environment"]["pc_presence"] == "AT_DESK"

    block = format_context_block(norm)
    assert "origin=watch" in block
    assert "trigger=pinch_gesture" in block
    assert "pc_presence=AT_DESK" in block
    assert "hr=78bpm" in block
    assert "pc_media=playing" in block
