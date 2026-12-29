"""Домен «snowrunner»: штурман (Vision + Screen Ink) и управление грузовиком.

- snowrunner.navigate (executor=vps): снимает экран через vision.capture,
  строит маршрут проезда в открытом мире или на карте через snowrunner_nav,
  отправляет фигуру маршрута на ПК (snowrunner:ink_route) и озвучивает совет.
- snowrunner.<action> (executor=agent): клавиши грузовика, круиз-контроль,
  статус и бэкап сохранений, проверка логов модов.
"""

from __future__ import annotations

import json
import logging

from sakura_core.executor import AgentCommand, ExecutionContext, register_table

log = logging.getLogger("sakura.capabilities.snowrunner")


async def _snowrunner_navigate(ctx: ExecutionContext) -> tuple[str, bool]:
    import modules.state as st
    from plugins.gaming import snowrunner_nav
    from sakura_core.vision import ask, capture

    question = ask.question_from((ctx.extra or {}).get("text") or "Где лучше проехать?")
    device = ask.pick_device(ctx.device_id or None)
    if device is None:
        return ("Не понимаю, на какой компьютер смотреть: ни один не в сети или их несколько.", False)

    if not capture.supports(device):
        return ("Клиент на этом компьютере не умеет показывать мне экран.", False)

    try:
        result = await capture.request(device, "ask")
    except capture.CaptureError as e:
        return (ask.ERROR_TEXT.get(e.code, "Не получилось посмотреть на экран."), False)

    if isinstance(result, capture.Skipped):
        return (ask.SKIP_TEXT.get(result.reason, "Не получилось снять экран."), result.reason == "private_window")

    try:
        plan = await snowrunner_nav.analyze_frame(result.image, result.mime, question)
    except Exception as e:
        log.error("[snowrunner] ошибка Vision-навигатора: %s", type(e).__name__)
        return ("Не получилось рассмотреть дорогу на кадре.", False)

    has_marks = bool(plan["route_points"] or plan["winch_points"] or plan["hazards"])
    ws = ctx.device_ws if (ctx.device_ws is not None and ctx.device_id == device) else st.connected_devices.get(device)
    if has_marks and ws is not None:
        try:
            payload = {
                "type": "command",
                "action": "snowrunner:ink_route",
                "arg": json.dumps(plan, ensure_ascii=False),
            }
            await ws.send(json.dumps(payload, ensure_ascii=False))
        except Exception as e:
            log.debug("[snowrunner] не удалось отправить ink_route: %s", e)

    return (plan["advice"], True)


def _cruise(ctx: ExecutionContext) -> AgentCommand:
    pct = (ctx.param or "").strip() or "40"
    return AgentCommand("snowrunner:cruise", arg=pct)


SNOWRUNNER_COMMANDS = {
    "snowrunner.navigate": _snowrunner_navigate,
    "snowrunner.awd": AgentCommand("snowrunner:awd"),
    "snowrunner.diff": AgentCommand("snowrunner:diff"),
    "snowrunner.handbrake": AgentCommand("snowrunner:handbrake"),
    "snowrunner.engine": AgentCommand("snowrunner:engine"),
    "snowrunner.winch_quick": AgentCommand("snowrunner:winch_quick"),
    "snowrunner.winch_release": AgentCommand("snowrunner:winch_release"),
    "snowrunner.lights": AgentCommand("snowrunner:lights"),
    "snowrunner.horn": AgentCommand("snowrunner:horn"),
    "snowrunner.functions": AgentCommand("snowrunner:functions"),
    "snowrunner.map": AgentCommand("snowrunner:map"),
    "snowrunner.camera": AgentCommand("snowrunner:camera"),
    "snowrunner.gear_low": AgentCommand("snowrunner:gear_low"),
    "snowrunner.gear_high": AgentCommand("snowrunner:gear_high"),
    "snowrunner.gear_auto": AgentCommand("snowrunner:gear_auto"),
    "snowrunner.gear_reverse": AgentCommand("snowrunner:gear_reverse"),
    "snowrunner.cruise": _cruise,
    "snowrunner.cruise_off": AgentCommand("snowrunner:cruise_off"),
    "snowrunner.save_backup": AgentCommand("snowrunner:save_backup"),
    "snowrunner.status": AgentCommand("snowrunner:status"),
    "snowrunner.logs": AgentCommand("snowrunner:logs"),
}

register_table(SNOWRUNNER_COMMANDS)
