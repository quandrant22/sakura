"""Тесты серверного Vision-штурмана SnowRunner (snowrunner_nav и capabilities.snowrunner)."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from sakura_core import snowrunner_nav
from sakura_core.executor import ExecutionContext
from sakura_core.vision import capture


def test_parse_nav_plan_clamps_and_parses_json():
    raw = """```json
    {
      "mode": "open_world",
      "route_points": [[900, 500], [600, 350], [1200, -10]],
      "winch_points": [[300, 200]],
      "hazards": [[500, 550, 750, 800]],
      "advice": "Объезжай яму слева вдоль сосен."
    }
    ```"""
    plan = snowrunner_nav.parse_nav_plan(raw)
    assert plan["mode"] == "open_world"
    assert plan["route_points"] == [[900, 500], [600, 350], [1000, 0]]
    assert plan["winch_points"] == [[300, 200]]
    assert plan["hazards"] == [[500, 550, 750, 800]]
    assert "сосен" in plan["advice"]


def test_snowrunner_navigate_sends_ink_route_and_speaks(monkeypatch):
    from capabilities import snowrunner as cap_sr

    sent_ws = []

    class FakeWs:
        async def send(self, msg):
            sent_ws.append(json.loads(msg))

    ws = FakeWs()
    monkeypatch.setattr("sakura_core.vision.ask.pick_device", lambda d: "laptop")
    monkeypatch.setattr("sakura_core.vision.capture.supports", lambda d: True)

    async def fake_request(device, purpose, **kw):
        return capture.Frame(device_id=device, image=b"\xff\xd8\xff\xe0test", mime="image/jpeg", title="SnowRunner")

    async def fake_analyze(image, mime, question=""):
        return {
            "mode": "open_world",
            "route_points": [[850, 500], [600, 380]],
            "winch_points": [[420, 260]],
            "hazards": [[550, 500, 750, 750]],
            "advice": "Держись левее вдоль кромки, там суше.",
        }

    monkeypatch.setattr("sakura_core.vision.capture.request", fake_request)
    monkeypatch.setattr("sakura_core.snowrunner_nav.analyze_frame", fake_analyze)

    ctx = ExecutionContext(device_ws=ws, device_id="laptop", extra={"text": "где лучше проехать"})
    reply, ok = asyncio.run(cap_sr._snowrunner_navigate(ctx))
    assert ok is True
    assert "левее" in reply
    assert len(sent_ws) == 1
    assert sent_ws[0]["type"] == "command"
    assert sent_ws[0]["action"] == "snowrunner:ink_route"
    arg_plan = json.loads(sent_ws[0]["arg"])
    assert arg_plan["route_points"] == [[850, 500], [600, 380]]
