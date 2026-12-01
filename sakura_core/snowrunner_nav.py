"""sakura_core.snowrunner_nav — Vision-штурман для SnowRunner (открытый мир и карта).

Анализирует кадр игры через Gemini Vision и возвращает:
  - route_points: цепочку точек [y, x] (0..1000) оптимальной траектории проезда
  - winch_points: точки [y, x] (0..1000) надёжных деревьев/столбов под лебёдку
  - hazards: опасные зоны [ymin, xmin, ymax, xmax] (0..1000) — глубокая колея, яма, крен
  - advice: короткую голосовую подсказку штурмана на русском языке.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import config

log = logging.getLogger("sakura.snowrunner_nav")

NAV_PROMPT = (
    "Ты — опытный штурман-напарница в игре SnowRunner. Посмотри на кадр из игры "
    "(это либо 3D-вид дороги/бездорожья перед грузовиком, либо открытая тактическая карта).\n"
    "Вопрос водителя: «{question}».\n\n"
    "Определи оптимальную и безопасную траекторию объезда глубокой грязи, воды, пней и опасного крена "
    "(по твёрдой кромке, камням или вдоль деревьев). Если видны крепкие деревья или столбы рядом "
    "с маршрутом, отметь их как точки для лебёдки.\n\n"
    "Верни СТРОГО валидный JSON без markdown:\n"
    "{{\n"
    '  "mode": "open_world" | "map",\n'
    '  "route_points": [[y, x], ...],\n'
    '  "winch_points": [[y, x], ...],\n'
    '  "hazards": [[ymin, xmin, ymax, xmax], ...],\n'
    '  "advice": "короткий совет водителю на русском (1-2 предложения, без смайликов)"\n'
    "}}\n"
    "Координаты — строго целые числа от 0 до 1000 (0,0 = верхний левый угол)."
)


def _clamp_1000(val: Any) -> int:
    return max(0, min(1000, int(round(float(val)))))


def _clean_point(pt: Any) -> list[int] | None:
    if not isinstance(pt, (list, tuple)) or len(pt) < 2:
        return None
    try:
        return [_clamp_1000(pt[0]), _clamp_1000(pt[1])]
    except (TypeError, ValueError):
        return None


def _clean_box(box: Any) -> list[int] | None:
    if not isinstance(box, (list, tuple)) or len(box) < 4:
        return None
    try:
        y1, x1, y2, x2 = (_clamp_1000(box[i]) for i in range(4))
        return [min(y1, y2), min(x1, x2), max(y1, y2), max(x1, x2)]
    except (TypeError, ValueError):
        return None


def parse_nav_plan(raw: str) -> dict[str, Any]:
    """Разбирает ответ Vision-модели в безопасный структурированный план маршрута."""
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.S).strip()
    if not text:
        return {
            "mode": "open_world",
            "route_points": [],
            "winch_points": [],
            "hazards": [],
            "advice": "Не удалось рассмотреть дорогу на кадре.",
        }
    try:
        data = json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if not m:
            return {
                "mode": "open_world",
                "route_points": [],
                "winch_points": [],
                "hazards": [],
                "advice": text[:220],
            }
        data = json.loads(m.group(0))

    if not isinstance(data, dict):
        data = {}

    route_points = [p for p in (_clean_point(x) for x in (data.get("route_points") or [])[:6]) if p]
    winch_points = [p for p in (_clean_point(x) for x in (data.get("winch_points") or [])[:3]) if p]
    hazards = [b for b in (_clean_box(x) for x in (data.get("hazards") or [])[:4]) if b]
    mode = "map" if data.get("mode") == "map" else "open_world"
    advice = str(data.get("advice") or "").strip()
    if not advice:
        advice = "Отметила ориентиры проезда на экране." if route_points else "Попробуй взять левее по более твёрдому краю."

    return {
        "mode": mode,
        "route_points": route_points,
        "winch_points": winch_points,
        "hazards": hazards,
        "advice": advice,
    }


async def analyze_frame(image: bytes, mime: str, question: str = "") -> dict[str, Any]:
    """Запускает Vision-анализ дороги/карты SnowRunner и возвращает план маршрута."""
    from google.genai import types as T
    from sakura_core.llm import clean_reply, generate

    q = (question or "Где лучше проехать и за что зацепить лебёдку?").strip()[:240]
    prompt = NAV_PROMPT.format(question=q)
    t0 = time.monotonic()
    try:
        raw = await generate(
            [
                T.Part(inline_data=T.Blob(mime_type=mime, data=image)),
                T.Part(text=prompt),
            ],
            chain=config.VISION_MODEL_CHAIN,
            response_mime_type="application/json",
            max_tokens=450,
            safety=False,
            thinking=False,
        )
    finally:
        image = b""

    plan = parse_nav_plan(clean_reply(raw or ""))
    log.info(
        "[snowrunner_nav] %s: %d точек пути, %d лебёдок, %d ям за %.1fс",
        plan["mode"], len(plan["route_points"]), len(plan["winch_points"]),
        len(plan["hazards"]), time.monotonic() - t0,
    )
    return plan
