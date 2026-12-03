"""Домен «расписание вуза» (feat/schedule): schedule.* — executor=vps.

Данные — sakura_core/schedule (хранилище на VPS). Голос — коротко, без
скобок в названиях; Telegram — списком с преподавателем и видом занятия.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sakura_core.executor import ExecutionContext, Handler, register_table
from sakura_core.schedule import query
from sakura_core.speech_format import format_date_ru, humanize_dates_and_abbrevs

log = logging.getLogger("sakura.schedule")

PUSH_HINT = "Откройте страницу расписания вуза и нажмите закладку «Сакура: расписание» — обновлю."


def _now() -> datetime:
    # Наивное локальное время — как во всей Сакуре (R10).
    return datetime.now()  # noqa: DTZ005


def _voice(ctx: ExecutionContext) -> bool:
    return (ctx.extra or {}).get("source") != "telegram"


def _no_data() -> str:
    from sakura_core.schedule.sync import auto_source
    if auto_source() is not None:
        return "Расписания у меня пока нет — сейчас загружу. Спросите через минуту или скажите «обнови расписание»."
    return "Расписания у меня пока нет. " + PUSH_HINT


def _stale_note(now: datetime) -> str:
    at = query.get_store().fetched_at()
    if at is not None and query.is_stale(now):
        return f" Данные от {format_date_ru(at.day, at.month)} — могли устареть."
    return ""


async def _day(ctx: ExecutionContext, offset: int) -> tuple[str, bool]:
    now = _now()
    if not query.has_data():
        return (_no_data(), True)
    text = query.describe_day(now.date() + timedelta(days=offset), now, voice=_voice(ctx))
    return (humanize_dates_and_abbrevs(text + _stale_note(now)), True)


async def _today(ctx: ExecutionContext) -> tuple[str, bool]:
    return await _day(ctx, 0)


async def _tomorrow(ctx: ExecutionContext) -> tuple[str, bool]:
    return await _day(ctx, 1)


async def _week(ctx: ExecutionContext) -> tuple[str, bool]:
    now = _now()
    if not query.has_data():
        return (_no_data(), True)
    return (humanize_dates_and_abbrevs(query.describe_week(now, voice=_voice(ctx)) + _stale_note(now)), True)


async def _next(ctx: ExecutionContext) -> tuple[str, bool]:
    now = _now()
    if not query.has_data():
        return (_no_data(), True)
    return (humanize_dates_and_abbrevs(query.describe_next(now, voice=_voice(ctx)) + _stale_note(now)), True)


async def _refresh(_ctx: ExecutionContext) -> tuple[str, bool]:
    from sakura_core.schedule.sync import auto_source, sync_auto
    src = auto_source()
    if src is None:
        return (PUSH_HINT, True)
    res = await sync_auto(src, _now())
    if res.ok:
        return (f"Обновила расписание: {res.summary()}.", True)
    if res.error == "blocked":
        where = "ЭИОС" if src == "eios" else "Сайт вуза"
        return (f"{where} не пускает сервер. " + PUSH_HINT, False)
    return (f"Не получилось обновить: {res.summary()}.", False)


SCHEDULE_HANDLERS: dict[str, Handler] = {
    "schedule.today": _today,
    "schedule.tomorrow": _tomorrow,
    "schedule.week": _week,
    "schedule.next": _next,
    "schedule.refresh": _refresh,
}

register_table(SCHEDULE_HANDLERS)
