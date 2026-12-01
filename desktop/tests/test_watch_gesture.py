"""Tests for watch gesture wake routing and independent wake/gesture toggles."""
from __future__ import annotations

import asyncio
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

from desktop.core.agent import Agent
from desktop.core.service import CoreService, DEFAULT_SETTINGS, SETTINGS_KEYS


class _FakeWS:
    def __init__(self):
        self.sent = []

    async def send(self, data):
        self.sent.append(json.loads(data))


class _FakeHearing:
    def __init__(self, mic_enabled=True):
        self.mic_enabled = mic_enabled
        self.wake_sensitivity = "auto"
        self.wake_word_enabled = True
        self.followup_calls = 0

    def open_followup(self, seconds=0):
        self.followup_calls += 1


class _FakePlayer:
    def __init__(self):
        self.interrupted = 0

    def interrupt(self):
        self.interrupted += 1


def _make_agent(mic_enabled=True, watch_gesture_enabled=True):
    agent = Agent.__new__(Agent)
    agent._ws = _FakeWS()
    agent._abort_flag = False
    agent._local_results = {}
    agent.hearing = _FakeHearing(mic_enabled=mic_enabled)
    agent.player = _FakePlayer()
    agent.watch_gesture_enabled = watch_gesture_enabled
    agent.states = []
    agent._set_state = lambda s: agent.states.append(s)
    return agent


def test_watch_gesture_wakes_pc_mic_when_enabled():
    agent = _make_agent(mic_enabled=True, watch_gesture_enabled=True)
    asyncio.run(agent._run_command("voice.listen_now", "g1", "watch_gesture", confirmed=True))

    assert agent.player.interrupted == 1
    assert agent.hearing.followup_calls == 1
    assert agent.states == ["listening"]
    assert agent._ws.sent[-1]["ok"] is True


def test_watch_gesture_ignored_when_disabled():
    agent = _make_agent(mic_enabled=True, watch_gesture_enabled=False)
    asyncio.run(agent._run_command("voice.listen_now", "g2", "watch_gesture", confirmed=True))

    assert agent.hearing.followup_calls == 0
    assert agent.states == []
    assert agent._ws.sent[-1]["status"] == "noop"


def test_service_settings_include_independent_wake_and_gesture_toggles():
    assert "wake_word_enabled" in DEFAULT_SETTINGS
    assert "watch_gesture_enabled" in DEFAULT_SETTINGS
    assert "watch_gesture_target" in DEFAULT_SETTINGS
    assert {"wake_word_enabled", "watch_gesture_enabled", "watch_gesture_target"} <= SETTINGS_KEYS

    fake_hearing = _FakeHearing()
    fake_agent = SimpleNamespace(hearing=fake_hearing, stt_replacements=[])
    fake_settings = SimpleNamespace(
        items=lambda: {"wake_word_enabled": False, "watch_gesture_enabled": True}
    )
    svc = CoreService.__new__(CoreService)
    svc._agent = fake_agent
    svc.settings = fake_settings
    svc._apply_voice_settings()

    assert fake_hearing.wake_word_enabled is False
    assert fake_agent.watch_gesture_enabled is True


def test_watchface_xml_valid_wff_v1():
    wf_path = (
        Path(__file__).resolve().parents[2]
        / "mobile"
        / "android"
        / "watchface"
        / "src"
        / "main"
        / "res"
        / "raw"
        / "watchface.xml"
    )
    raw = wf_path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    root = ET.fromstring(raw.decode("utf-8"))
    assert root.tag == "WatchFace"
    assert root.find(".//DigitalClock") is None
    assert root.find(".//PartAnimatedImage") is not None
    slots = root.findall("./Scene/ComplicationSlot")
    assert [s.attrib["slotId"] for s in slots] == ["0", "1", "2", "3"]
