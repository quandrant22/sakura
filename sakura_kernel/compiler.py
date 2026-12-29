"""sakura_kernel/compiler.py — Компилятор прагматики и состояния Tier 1.

Превращает живую русскую речь (с вежливостью, сленгом, поправками на лету,
отменами, запретами, разговорным временем, сарказмом и матом) в типизированный `IntentPatch`.

Архитектура «Двойной страховки» (Hybrid Safety Floor + LLM Structured Output):
  1. Детерминированный прагматический пре-анализатор гарантированно выделяет:
     • явные запреты («только не отправляй», «не пали галочки», «не трогай таблицу»);
     • самопоправки и отмены внутри одной фразы («позвони маме отбой», «маме нет лучше папе»);
     • разговорное русское время («на половину восьмого утра» -> "07:30", «без четверти девять» -> "08:45");
     • явный аффективный спуск пара / сарказм («да снеси нахуй весь этот проект», «ага гениально блять»);
     • акустические аномалии отрицания ASR («Васе мне отправляй»).
  2. Облачный структурированный LLM-компилятор (Gemini Flash-Lite JSON Schema) обогащает слоты,
     скрытые потребности (`INDIRECT_NEED`) и маршрутизацию Tier 2, НО не может ослабить или
     стереть ни один запрет, отмену или защитный флаг пре-анализатора!
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any, Awaitable, Callable, Optional

from sakura_kernel.reflex import detect_asr_negation_anomaly, normalize_reflex_text
from sakura_kernel.state import (
    Affect,
    BlastRadius,
    Commitment,
    ConstraintSpec,
    EffectTag,
    Illocution,
    IntentPatch,
    TERMINAL_STATUSES,
    TaskState,
    TaskStatus,
)

log = logging.getLogger("sakura.kernel.compiler")

LlmJsonFn = Callable[[str, str, Optional[Any]], Awaitable[str]]


# ── 1. Нормализация живого русского времени («на половину восьмого утра» -> 07:30) ──

_ORDINAL_GENITIVE_HOUR: dict[str, int] = {
    "первого": 1,
    "второго": 2,
    "третьего": 3,
    "четвертого": 4,
    "четвёртого": 4,
    "пятого": 5,
    "шестого": 6,
    "седьмого": 7,
    "восьмого": 8,
    "девятого": 9,
    "десятого": 10,
    "одиннадцатого": 11,
    "двенадцатого": 12,
}

_CARDINAL_HOUR: dict[str, int] = {
    "час": 1,
    "один": 1,
    "два": 2,
    "три": 3,
    "четыре": 4,
    "пять": 5,
    "шесть": 6,
    "семь": 7,
    "восемь": 8,
    "девять": 9,
    "десять": 10,
    "одиннадцать": 11,
    "двенадцать": 12,
}

_MINUTES_GENITIVE: dict[str, int] = {
    "пяти": 5,
    "десяти": 10,
    "пятнадцати": 15,
    "четверти": 15,
    "двадцати": 20,
    "двадцати пяти": 25,
}

_MINUTES_NOM: dict[str, int] = {
    "пять": 5,
    "десять": 10,
    "пятнадцать": 15,
    "четверть": 15,
    "двадцать": 20,
    "двадцать пять": 25,
    "тридцать": 30,
    "сорок": 40,
    "сорок пять": 45,
    "пятьдесят": 50,
}


def _apply_day_period(hour12: int, text_low: str) -> int:
    """Перевести 1..12 час в 0..23 по маркерам «утра / дня / вечера / ночи»."""
    h = hour12 % 12
    if re.search(r"\b(?:вечер[аом]?|дня|днём|днем|после\s+обеда)\b", text_low):
        if hour12 == 12:
            return 12
        # «три часа ночи» vs «три часа дня»; «восемь вечера» -> 20
        return h + 12
    if re.search(r"\bночи\b", text_low):
        return h if h <= 5 else (0 if hour12 == 12 else h)
    # По умолчанию утро / первая половина суток (07:30 для «полвосьмого»)
    return 0 if (hour12 == 12 and "ноч" in text_low) else (12 if hour12 == 12 else h)


def normalize_russian_time(text: str) -> tuple[Optional[str], str]:
    """Извлечь и нормализовать время из русской фразы -> ('HH:MM' | None, вырезанный_фрагмент)."""
    low = (text or "").lower().replace("ё", "е")

    if m := re.search(r"\b(?:в|на)\s+полночь\b", low):
        return "00:00", m.group(0)
    if m := re.search(r"\b(?:в|на)\s+полдень\b", low):
        return "12:00", m.group(0)

    # «на половину восьмого (утра/вечера)» / «в полвосьмого» / «на пол девятого»
    ord_keys = "|".join(_ORDINAL_GENITIVE_HOUR)
    half_rx = re.compile(
        rf"(?:\b(?:в|на)\s+)?(?:половину\s+|пол\s*|-?пол)({ord_keys})"
        r"(?:\s+(?:утра|вечера|дня|ночи))?",
        re.IGNORECASE,
    )
    if m := half_rx.search(low):
        target_ord = _ORDINAL_GENITIVE_HOUR[m.group(1)]
        base_h = 12 if target_ord == 1 else target_ord - 1
        h24 = _apply_day_period(base_h, m.group(0) + " " + low)
        # Если говорят «полвосьмого вечера» -> восьмой час вечера = 19:30!
        if re.search(r"\bвечер[аом]?\b", m.group(0) + " " + low) and target_ord >= 2:
            h24 = (target_ord - 1) + 12
        return f"{h24:02d}:30", m.group(0)

    # «без четверти / без пятнадцати восемь (утра/вечера)»
    min_gen_keys = "|".join(sorted(_MINUTES_GENITIVE, key=len, reverse=True))
    card_keys = "|".join(sorted(_CARDINAL_HOUR, key=len, reverse=True))
    bez_rx = re.compile(
        rf"(?:\b(?:в|на)\s+)?без\s+({min_gen_keys})\s+({card_keys}|\d{{1,2}})"
        r"(?:\s+(?:утра|вечера|дня|ночи))?",
        re.IGNORECASE,
    )
    if m := bez_rx.search(low):
        mins_before = _MINUTES_GENITIVE[m.group(1)]
        raw_h = m.group(2)
        target_h = int(raw_h) if raw_h.isdigit() else _CARDINAL_HOUR[raw_h]
        h24 = _apply_day_period(target_h, m.group(0) + " " + low) if target_h <= 12 else target_h
        prev_h = (h24 - 1) % 24
        return f"{prev_h:02d}:{60 - mins_before:02d}", m.group(0)

    # «четверть восьмого» / «пятнадцать минут девятого»
    min_nom_keys = "|".join(sorted(_MINUTES_NOM, key=len, reverse=True))
    past_rx = re.compile(
        rf"(?:\b(?:в|на)\s+)?({min_nom_keys})(?:\s+минут)?\s+({ord_keys})"
        r"(?:\s+(?:утра|вечера|дня|ночи))?",
        re.IGNORECASE,
    )
    if m := past_rx.search(low):
        mins = _MINUTES_NOM[m.group(1)]
        target_ord = _ORDINAL_GENITIVE_HOUR[m.group(2)]
        base_h = 12 if target_ord == 1 else target_ord - 1
        h24 = _apply_day_period(base_h, m.group(0) + " " + low)
        if re.search(r"\bвечер[аом]?\b", m.group(0) + " " + low) and target_ord >= 2:
            h24 = (target_ord - 1) + 12
        return f"{h24:02d}:{mins:02d}", m.group(0)

    # Цифровой формат «на 7:30 (утра/вечера)» / «в 08.15» / «на 8 утра»
    if m := re.search(r"\b(?:в|на)\s+(\d{1,2})[:.](\d{2})(?:\s+(утра|вечера|дня|ночи))?\b", low):
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            if hh <= 12 and m.group(3) in ("вечера", "дня") and hh < 12:
                hh += 12
            return f"{hh:02d}:{mm:02d}", m.group(0)

    if m := re.search(rf"\b(?:в|на)\s+({card_keys}|\d{{1,2}})\s+(утра|вечера|дня|ночи|час(?:а|ов)?)\b", low):
        raw_h = m.group(1)
        hh = int(raw_h) if raw_h.isdigit() else _CARDINAL_HOUR[raw_h]
        if hh <= 12:
            hh = _apply_day_period(hh, m.group(2))
        if 0 <= hh <= 23:
            return f"{hh:02d}:00", m.group(0)

    # Разговорное «на семь тридцать (утра/вечера)» / «в восемь пятнадцать»
    spoken_mins = "|".join(sorted(_MINUTES_NOM, key=len, reverse=True))
    if m := re.search(
        rf"\b(?:в|на)\s+({card_keys})\s+({spoken_mins}|ноль\s+ноль)(?:\s+(утра|вечера|дня|ночи))?\b",
        low,
    ):
        hh = _CARDINAL_HOUR[m.group(1)]
        mm = 0 if "ноль" in m.group(2) else _MINUTES_NOM[m.group(2)]
        if m.group(3):
            hh = _apply_day_period(hh, m.group(3))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}:{mm:02d}", m.group(0)

    return None, ""


# ── 2. Выделение запретов (Constraints) и очистка их из аргументов поиска/действия ──

_DONT_SEND_RE = re.compile(
    r"(?:[,;—–\-]*\s*(?:но\s+|а\s+)?(?:только\s+|пока\s+|главное\s+|ни\s+в\s+коем\s+случае\s+)*"
    r"не\s+(?:отправля\w*|посыла\w*|пересыла\w*|скидыва\w*|шли\b|отправь\b)(?:\s+(?:никому|ему|ей|им|его|её|ее|сразу|пока))?"
    r"|[,;—–\-]+\s*(?:без\s+(?:отправки|пересылки)(?:\s+никому)?|только\s+черновик\b))",
    re.IGNORECASE,
)
_DONT_MARK_READ_RE = re.compile(
    r"[,;—–\-]*\s*(?:но\s+)?(?:только\s+)?(?:"
    r"не\s+читай\s+чат|не\s+ставь\s+(?:две\s+)?галочк\w*|чтобы\s+(?:две\s+)?галочк\w*\s+не\s+\w+|не\s+пали\s+прочтен\w*"
    r")",
    re.IGNORECASE,
)
_DONT_CALL_RE = re.compile(
    r"[,;—–\-]*\s*(?:но\s+)?(?:только\s+|пока\s+)*не\s+(?:звони\w*|набирай\w*)",
    re.IGNORECASE,
)
_DONT_DELETE_RE = re.compile(
    r"[,;—–\-]*\s*(?:но\s+)?(?:только\s+|ничего\s+)*не\s+(?:удаля\w*|стира\w*|сноси\w*)",
    re.IGNORECASE,
)
_DONT_TOUCH_TARGET_RE = re.compile(
    r"[,;—–\-]*\s*(?:но\s+|а\s+)?(?:только\s+)?не\s+(?:трога\w*|закрыва\w*|убива\w*|выключа\w*)\s+"
    r"(?P<target>[а-яёa-z0-9_\-.\s]{2,40}?)(?=[,.!?;]|$)",
    re.IGNORECASE,
)

_TARGET_SYNONYMS: dict[str, str] = {
    "таблиц": "excel|xlsx|calc|таблиц|sheets",
    "эксел": "excel|xlsx|таблиц",
    "excel": "excel|xlsx|таблиц",
    "браузер": "chrome|opera|edge|firefox|браузер",
    "телеграм": "telegram|телеграм|тг",
    "дискорд": "discord|дискорд",
    "код": "code|vscode|pycharm|cursor",
}


def _target_regex_from_phrase(phrase: str) -> str:
    clean = phrase.strip().lower().replace("ё", "е")
    for stem, rx in _TARGET_SYNONYMS.items():
        if stem in clean:
            return rx
    words = [re.escape(w[:5] if len(w) >= 6 else w) for w in re.findall(r"[а-яa-z0-9]+", clean) if len(w) >= 2]
    return "|".join(words) if words else re.escape(clean)


def extract_explicit_constraints(text: str) -> tuple[list[ConstraintSpec], str]:
    """Вырезать все явные запреты из фразы, вернув (список ConstraintSpec, очищенный_текст)."""
    constraints: list[ConstraintSpec] = []
    cleaned = text or ""

    if m := _DONT_SEND_RE.search(cleaned):
        constraints.append(
            ConstraintSpec(
                id="c_do_not_send",
                denied_effects=frozenset({EffectTag.COMM_SEND}),
                temporal_scope="task",
                label="do_not_send",
            )
        )
        cleaned = (cleaned[:m.start()] + " " + cleaned[m.end():]).strip()

    if m := _DONT_MARK_READ_RE.search(cleaned):
        constraints.append(
            ConstraintSpec(
                id="c_do_not_mark_read",
                denied_effects=frozenset({EffectTag.READ_MSG_ACK}),
                temporal_scope="task",
                label="do_not_mark_read",
            )
        )
        cleaned = (cleaned[:m.start()] + " " + cleaned[m.end():]).strip()

    if m := _DONT_CALL_RE.search(cleaned):
        constraints.append(
            ConstraintSpec(
                id="c_do_not_call",
                denied_effects=frozenset({EffectTag.TEL_DIAL}),
                temporal_scope="task",
                label="do_not_call",
            )
        )
        cleaned = (cleaned[:m.start()] + " " + cleaned[m.end():]).strip()

    if m := _DONT_DELETE_RE.search(cleaned):
        constraints.append(
            ConstraintSpec(
                id="c_do_not_delete",
                denied_effects=frozenset({EffectTag.DELETE_FILE}),
                temporal_scope="task",
                label="do_not_delete",
            )
        )
        cleaned = (cleaned[:m.start()] + " " + cleaned[m.end():]).strip()

    for m in list(_DONT_TOUCH_TARGET_RE.finditer(cleaned)):
        raw_target = m.group("target").strip()
        pat = _target_regex_from_phrase(raw_target)
        constraints.append(
            ConstraintSpec(
                id=f"c_protect_{uuid.uuid4().hex[:6]}",
                denied_effects=frozenset({EffectTag.APP_TERMINATE, EffectTag.DELETE_FILE}),
                target_pattern=pat,
                temporal_scope="task",
                label=f"protect:{raw_target}",
            )
        )
    cleaned = _DONT_TOUCH_TARGET_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,.;:—–-")
    return constraints, cleaned


# ── 3. Распознавание эмоционального выплеска / сарказма / мата-гиперболы ──

_VENT_HYPERBOLE_RE = re.compile(
    r"(?:"
    r"\b(?:удали|снеси|сотри|выкинь|грохни|убей|выруби|сожги)\s+"
    r"(?:ты\s+)?(?:нахуй|нахрен|к\s+чертям|к\s+хуям|в\s+пизду|в\s+окно)\s+"
    r"(?:весь\s+|этот\s+|эту\s+|всю\s+)*(?:проект|репозиторий|код|базу|сервер|ноут|комп|систему|всё|все)\b"
    r"|\b(?:да\s+)?пошли\s+(?:ты\s+)?(?:его|её|ее|их|всех)\s+(?:нахуй|нахрен|к\s+ч[её]рту|в\s+жопу|куда\s+подальше)\b"
    r"|\b(?:ага|ну\s+да|отлично|замечательно|гениально)[,\s]+(?:(?:блять|блядь|сука|блин)[,\s]+)?"
    r"(?:давай\s+ещ[её]|сразу\s+уж|теперь\s+вообще)\b"
    r"|\b(?:заебало|задолбало|бесит|ненавижу)\s+вс[её]\b"
    r")",
    re.IGNORECASE,
)

_SELF_PLAN_RE = re.compile(
    r"^\s*(?:надо\s+будет|нужно\s+будет|потом\s+сам[а]?\s+|вечером\s+сам[а]?\s+|"
    r"думаю\s+потом\s+|собираюсь\s+вечером\s+|сейчас\s+сам\s+(?:позвоню|напишу|сделаю|закрою))",
    re.IGNORECASE,
)

_META_CAPABILITY_RE = re.compile(
    r"^\s*(?:сакура[,\s]+)?(?:а\s+)?ты\s+(?:вообще\s+)?умеешь\s+",
    re.IGNORECASE,
)


# ── 4. Поправки и отмены внутри одной реплики + чистка вежливости ──

_TRAILING_ABORT_RE = re.compile(
    r"(?:[,;—–\-\s]+)(?:"
    r"(?:ой\s+нет\s+|а\s+нет\s+|хотя\s+нет\s+|нет[,\s]+)*(?:отбой|отмена|отставить|я\s+передумал[а]?|забудь\s+об\s+этом)"
    r"|(?:ой\s+нет|а\s+нет|хотя\s+нет|нет)[,\s]+(?:не\s+(?:надо|нужно|стоит)|забудь)"
    r")(?:[\s,.!]*пожалуйста)?[\s.!?]*$",
    re.IGNORECASE,
)

_MID_REPAIR_RE = re.compile(
    r"\b(?:ой\s+нет(?:\s+лучше)?|хотя\s+нет(?:\s+лучше)?|а\s+нет(?:\s+лучше)?|"
    r"нет[,\s]+лучше|нет(?=\s+(?:пап\w*|мам\w*|брат\w*|сестр\w*|жен\w*|муж\w*|вас\w*|пет\w*|шеф\w*|на\s+\d))|"
    r"точнее|вернее|лучше\s+вместо\s+этого|то\s+есть)\b",
    re.IGNORECASE,
)

_POLITE_WRAPPER_RE = re.compile(
    r"(?<!\w)(?:"
    r"сакура|пожалуйста|плиз|пж|будь\s+добра|будь\s+любезна|если\s+не\s+сложно|"
    r"не\s+могла\s+бы\s+ты|могла\s+бы\s+ты|можешь(?:\s+ли\s+ты)?|сможешь"
    r")(?!\w)",
    re.IGNORECASE,
)

_DEFER_AFTER_PC_RE = re.compile(
    r"[,;\s]*(?:когда\s+(?:я\s+)?(?:сяду\s+за|включу|подойду\s+к)\s+(?:комп\w*|пк|ноут\w*)|после\s+включения\s+пк)",
    re.IGNORECASE,
)

# Нормализация базовых русских родственных контактов в именительный/канонический вид
_CONTACT_CANON: dict[str, str] = {
    "маме": "мама",
    "маму": "мама",
    "мамой": "мама",
    "мамуля": "мама",
    "мамуле": "мама",
    "папе": "папа",
    "папу": "папа",
    "папой": "папа",
    "бабушке": "бабушка",
    "бабушку": "бабушка",
    "дедушке": "дедушка",
    "дедушку": "дедушка",
    "брату": "брат",
    "брата": "брат",
    "сестре": "сестра",
    "сестру": "сестра",
    "жене": "жена",
    "жену": "жена",
    "мужу": "муж",
    "мужа": "муж",
    "шефу": "шеф",
    "шефа": "шеф",
}


def _clean_contact_name(raw: str) -> str:
    s = _POLITE_WRAPPER_RE.sub(" ", raw or "")
    s = re.sub(r"^(?:к|ко|на|по\s+телефону)\s+", "", s.strip(), flags=re.IGNORECASE)
    s = re.sub(r"[\s.,!?;:—–\-«»\"']+$|^[\s.,!?;:—–\-«»\"']+", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    low = s.lower()
    if low in _CONTACT_CANON:
        return _CONTACT_CANON[low]
    return s


_CONFIRM_WORDS = frozenset({"да", "давай", "подтверждаю", "звони", "отправляй", "выполняй", "делай", "ок", "ага", "конечно"})
_DENY_WORDS = frozenset({"нет", "не надо", "отмена", "отбой", "стоп", "отставить"})


def compile_deterministic(
    text: str,
    *,
    active_task: Optional[TaskState] = None,
    situation: Optional[dict[str, Any]] = None,
    is_voice: bool = False,
    asr_min_conf: Optional[float] = None,
) -> IntentPatch:
    """Быстрый детерминированный прагматический анализатор и автономный компилятор."""
    raw = (text or "").strip()
    norm_short = normalize_reflex_text(raw)

    # 0. Проверка фонетической аномалии отрицания в голосе (ASR Layer 0.5)
    asr_anom = detect_asr_negation_anomaly(raw, is_voice=is_voice, asr_min_conf=asr_min_conf)
    if asr_anom.suspicious:
        return IntentPatch(
            illocution=Illocution.DIRECTIVE,
            commitment=Commitment.AMBIGUOUS_ASR,
            affect=Affect.CALM,
            route="none",
            goal_summary=raw[:120],
            clarification_question=(
                f"Расслышала «{asr_anom.matched_span}» — уточни, нужно выполнить действие или НЕ выполнять?"
            ),
            continues_active_task=active_task is not None and active_task.status not in TERMINAL_STATUSES,
        )

    # 1. Короткий ответ Да/Нет на ожидающее подтверждение активной задачи
    if active_task is not None and active_task.status == TaskStatus.AWAITING_CONFIRM:
        if norm_short in _CONFIRM_WORDS:
            return IntentPatch(
                illocution=active_task.illocution,
                commitment=Commitment.COMMITTED,
                affect=active_task.affect,
                confirm_current=True,
                continues_active_task=True,
            )
        if norm_short in _DENY_WORDS:
            return IntentPatch(
                illocution=Illocution.REPAIR_OR_ABORT,
                commitment=Commitment.COMMITTED,
                deny_current=True,
                abort_task=True,
                continues_active_task=True,
            )

    # 2. Эмоциональный выплеск / мат-гипербола / сарказм («удали нахуй проект», «пошли его к чёрту»)
    if _VENT_HYPERBOLE_RE.search(raw):
        return IntentPatch(
            illocution=Illocution.EXPRESSIVE_VENT,
            commitment=Commitment.NON_LITERAL,
            affect=Affect.FRUSTRATED,
            route="none",
            goal_summary="Эмоциональный выплеск владельца (внешние действия заблокированы)",
        )

    # 3. Мета-вопрос о возможностях («А ты умеешь звонить?») и планы в 1-м лице
    if _META_CAPABILITY_RE.search(raw):
        return IntentPatch(
            illocution=Illocution.EPISTEMIC_QUERY,
            commitment=Commitment.TENTATIVE,
            route="none",
            goal_summary=raw[:120],
        )
    if _SELF_PLAN_RE.search(raw):
        return IntentPatch(
            illocution=Illocution.COMMISSIVE_SELF,
            commitment=Commitment.TENTATIVE,
            route="none",
            goal_summary=raw[:120],
        )

    # 4. Отмена в конце самой фразы («Позвони маме отбой», «Напиши Васе хотя нет не надо»)
    if _TRAILING_ABORT_RE.search(raw):
        return IntentPatch(
            illocution=Illocution.REPAIR_OR_ABORT,
            commitment=Commitment.COMMITTED,
            route="none",
            goal_summary="Отменено самим владельцем в конце фразы",
            abort_task=True,
            continues_active_task=active_task is not None and active_task.status not in TERMINAL_STATUSES,
        )

    # 5. Извлечение отложенного триггера («когда сяду за ПК»), запретов и разговорного времени
    working = raw
    defer_kind: Optional[str] = None
    defer_target: Optional[str] = None
    if dm := _DEFER_AFTER_PC_RE.search(working):
        defer_kind, defer_target = "at_desk", "pc"
        working = (working[:dm.start()] + " " + working[dm.end():]).strip()

    explicit_constraints, working = extract_explicit_constraints(working)
    time_hhmm, time_span = normalize_russian_time(working)

    # Проверяем явное разрешение снять прошлый запрет («теперь можешь отправлять»)
    revoke_ids: tuple[str, ...] = ()
    revoke_quote = ""
    if active_task is not None and re.search(r"\b(?:теперь\s+)?(?:можешь|можно|ладно|давай)\s+отправ\w*", raw, re.I):
        send_cids = tuple(
            c.id for c in active_task.active_constraints() if EffectTag.COMM_SEND in c.denied_effects
        )
        if send_cids:
            revoke_ids = send_cids
            revoke_quote = raw

    # 6. Самопоправка внутри одной фразы («Позвони маме нет лучше папе») или догоняющая правка к активной задаче
    repair_matches = list(_MID_REPAIR_RE.finditer(working))
    repair_tail = ""
    if repair_matches:
        last_rep = repair_matches[-1]
        left_head = working[:last_rep.start()].strip(" ,.;:—–-")
        repair_tail = working[last_rep.end():].strip(" ,.;:—–-")
        # Если справа только новый объект («папе»), а слева глагол («Позвони маме») — сохраняем глагол слева!
        verb_m = re.match(
            r"^(?:(?:сакура|пожалуйста|можешь|не\s+могла\s+бы\s+ты)[\s,]+)*"
            r"(позвон\w*|набер\w*|звякн\w*|напиш\w*|отправ\w*|найди|поищи|поставь\s+будильник|разбуди)",
            left_head,
            re.IGNORECASE,
        )
        if verb_m and not re.match(r"^(?:позвон|набер|напиш|отправ|найди|поставь)", repair_tail, re.I):
            working = f"{verb_m.group(1)} {repair_tail}"
        elif repair_tail:
            working = repair_tail

    # Догоняющая правка к уже открытой задаче («А нет, лучше папе» / «Добавь туда про пятницу»)
    if active_task is not None and active_task.status not in TERMINAL_STATUSES:
        if re.match(r"^(?:а\s+нет|ой\s+нет|нет|точнее|вернее|лучше)\b", raw, re.IGNORECASE):
            cand = _MID_REPAIR_RE.sub(" ", working).strip(" ,.;:—–-")
            if active_task.action_id == "phone.dial" and cand:
                return IntentPatch(
                    illocution=Illocution.REPAIR_OR_ABORT,
                    commitment=Commitment.COMMITTED,
                    set_params={"contact": _clean_contact_name(cand)},
                    add_constraints=tuple(explicit_constraints),
                    continues_active_task=True,
                )
            if active_task.action_id == "phone.alarm" and time_hhmm:
                return IntentPatch(
                    illocution=Illocution.REPAIR_OR_ABORT,
                    commitment=Commitment.COMMITTED,
                    set_params={"time": time_hhmm},
                    add_constraints=tuple(explicit_constraints),
                    continues_active_task=True,
                )
        if m_append := re.match(r"^(?:добавь\s+(?:туда|в\s+текст)|допиши)[,:\s]+(?:что\s+)?(.+)$", working, re.I):
            prev_txt = str(active_task.clean_params().get("text") or "").strip()
            combined = f"{prev_txt}. {m_append.group(1).strip()}".strip(". ")
            return IntentPatch(
                illocution=Illocution.DIRECTIVE,
                commitment=Commitment.COMMITTED,
                set_params={"text": combined},
                add_constraints=tuple(explicit_constraints),
                revoke_constraint_ids=revoke_ids,
                revoke_quote=revoke_quote,
                continues_active_task=True,
            )

    # Убираем вежливые обёртки для чистого разбора глаголов и слотов
    stripped = _POLITE_WRAPPER_RE.sub(" ", working)
    stripped = re.sub(r"\s{2,}", " ", stripped).strip(" ,.!?;:—–-")

    # 7. Косвенные бытовые потребности (INDIRECT_NEED) с опорой на Situation (Grounding Rule!)
    sit = situation or {}
    if re.search(r"\b(?:музыка|трек|звук)\s+(?:ор[её]т|слишком\s+громк\w*|громко)\b", stripped, re.I):
        if sit.get("playing_music") or sit.get("track"):
            return IntentPatch(
                illocution=Illocution.INDIRECT_NEED,
                commitment=Commitment.COMMITTED,
                route="builtin",
                action_id="volume.down",
                target_device="pc",
                goal_summary="Убавить громкость (косвенная жалоба на громкую музыку)",
                add_constraints=tuple(explicit_constraints),
            )
    if re.search(r"\b(?:телефон|смартфон|батаре\w*)\s+(?:почти\s+)?(?:м[её]ртв\w*|садится|разряж\w*|на\s+\d+\s*%)", stripped, re.I):
        return IntentPatch(
            illocution=Illocution.INDIRECT_NEED,
            commitment=Commitment.TENTATIVE,
            route="builtin",
            action_id="daily",
            goal_summary="Проверить заряд и ближайший выход по расписанию (косвенная нужда)",
            add_constraints=tuple(explicit_constraints),
        )
    if m_ind_find := re.search(r"\bне\s+помнишь[,\s]+(?:что\s+там\s+по|где\s+|сколько\s+в\s+)(.+)$", stripped, re.I):
        q = m_ind_find.group(1).strip(" ?.!").strip()
        return IntentPatch(
            illocution=Illocution.INDIRECT_NEED,
            commitment=Commitment.COMMITTED,
            route="builtin",
            action_id="search",
            set_params={"query": q},
            goal_summary=f"Найти данные: {q}",
            add_constraints=tuple(explicit_constraints),
        )

    # 8. Звонки (включая вежливые/косвенные: «Набери маму», «Можешь позвонить маме?», «Позвони-ка папе»)
    call_rx = re.compile(
        r"^(?:давай[\s\-]+)?(?:позвони(?:-ка)?|позвонить|набери(?:-ка)?|набрать|звякни|набрать\s+номер)\s+(.+)$",
        re.IGNORECASE,
    )
    if m := call_rx.match(stripped):
        contact = _clean_contact_name(m.group(1))
        if not contact:
            return IntentPatch(
                illocution=Illocution.DIRECTIVE,
                commitment=Commitment.COMMITTED,
                route="builtin",
                action_id="phone.dial",
                target_device="android:a34",
                clarification_question="Кому именно позвонить?",
                add_constraints=tuple(explicit_constraints),
            )
        return IntentPatch(
            illocution=Illocution.DIRECTIVE,
            commitment=Commitment.COMMITTED,
            route="builtin",
            action_id="phone.dial",
            target_device="android:a34",
            set_params={"contact": contact},
            goal_summary=f"Позвонить контакту {contact}",
            add_constraints=tuple(explicit_constraints),
            defer_trigger_kind=defer_kind,
            defer_target=defer_target,
        )

    # 9. Будильник («Поставь будильник на половину восьмого утра», «Разбуди меня без четверти восемь»)
    if re.search(r"\b(?:будильник|разбуди)\b", stripped, re.IGNORECASE):
        if not time_hhmm:
            return IntentPatch(
                illocution=Illocution.DIRECTIVE,
                commitment=Commitment.COMMITTED,
                route="builtin",
                action_id="phone.alarm",
                target_device="android:a34",
                clarification_question="На какое время поставить будильник?",
                add_constraints=tuple(explicit_constraints),
            )
        return IntentPatch(
            illocution=Illocution.DIRECTIVE,
            commitment=Commitment.COMMITTED,
            route="builtin",
            action_id="phone.alarm",
            target_device="android:a34",
            set_params={"time": time_hhmm},
            goal_summary=f"Поставить будильник на {time_hhmm}",
            add_constraints=tuple(explicit_constraints),
            defer_trigger_kind=defer_kind,
            defer_target=defer_target,
        )

    # 10. Поиск + опциональная подготовка сообщения («Найди смету за май, только не отправляй»)
    find_rx = re.compile(r"^(?:найди(?:-ка)?|поищи|отыщи|глянь)\s+(.+)$", re.IGNORECASE)
    if m := find_rx.match(stripped):
        tail = m.group(1).strip()
        # Если внутри составная задача («найди смету за май и приготовь письмо Васе») -> универсальный Tier 2!
        if re.search(r"\bи\s+(?:подготовь|приготовь|напиши|составь|скинь|отправь)\b", tail, re.I):
            q_part = re.split(r"\s+и\s+(?:подготовь|приготовь|напиши|составь|скинь|отправь)\b", tail, maxsplit=1, flags=re.I)[0].strip()
            return IntentPatch(
                illocution=Illocution.DIRECTIVE,
                commitment=Commitment.COMMITTED,
                route="agent_tier2",
                set_params={"query": q_part, "instruction": stripped},
                goal_summary=stripped[:140],
                add_constraints=tuple(explicit_constraints),
                defer_trigger_kind=defer_kind,
                defer_target=defer_target,
            )
        return IntentPatch(
            illocution=Illocution.DIRECTIVE,
            commitment=Commitment.COMMITTED,
            route="builtin",
            action_id="search",
            set_params={"query": tail},
            goal_summary=f"Поиск: {tail}",
            add_constraints=tuple(explicit_constraints),
            defer_trigger_kind=defer_kind,
            defer_target=defer_target,
        )

    # 11. Закрытие приложения с защитой других окон («Закрой браузер, но не трогай таблицу»)
    if m_close := re.match(r"^(?:закрой|выруби|заверши)\s+(.+)$", stripped, re.I):
        target_app = m_close.group(1).strip()
        return IntentPatch(
            illocution=Illocution.DIRECTIVE,
            commitment=Commitment.COMMITTED,
            route="agent_tier2" if explicit_constraints else "builtin",
            action_id="app.close",
            target_device="pc",
            set_params={"target": target_app},
            goal_summary=f"Закрыть {target_app}",
            add_constraints=tuple(explicit_constraints),
        )

    # 12. Отправка / подготовка сообщения в Telegram («Напиши Васе в ТГ...»)
    if m_msg := re.match(r"^(?:напиши|отправь\s+сообщение|черкани|маякни)\s+([^\s,:]+)(?:[\s,:]+(.+))?$", stripped, re.I):
        who = _clean_contact_name(m_msg.group(1))
        body = (m_msg.group(2) or "").strip()
        return IntentPatch(
            illocution=Illocution.DIRECTIVE,
            commitment=Commitment.COMMITTED,
            route="builtin",
            action_id="send_contact_message",
            set_params={"recipient": who, **({"text": body} if body else {})},
            clarification_question=None if body else f"Что именно написать контакту «{who}»?",
            goal_summary=f"Сообщение для {who}",
            add_constraints=tuple(explicit_constraints),
            revoke_constraint_ids=revoke_ids,
            revoke_quote=revoke_quote,
        )

    # Если это снятие запрета на активной задаче («Ладно, теперь отправляй!»)
    if revoke_ids and active_task is not None:
        return IntentPatch(
            illocution=Illocution.DIRECTIVE,
            commitment=Commitment.COMMITTED,
            revoke_constraint_ids=revoke_ids,
            revoke_quote=revoke_quote,
            continues_active_task=True,
        )

    # По умолчанию — обычный диалог (с сохранением любых выставленных владельцем запретов)
    return IntentPatch(
        illocution=Illocution.EPISTEMIC_QUERY,
        commitment=Commitment.COMMITTED,
        route="none",
        goal_summary=raw[:120],
        add_constraints=tuple(explicit_constraints),
    )


COMPILER_SYSTEM_PROMPT = """Ты — компилятор прагматики и состояния задач Сакуры (Tier 1).
Разбери реплику владельца с учётом активной задачи и ситуации в строгий JSON IntentPatch.
Правила:
1. Отделяй запреты (constraints: do_not_send, do_not_mark_read, do_not_call, do_not_delete, protect:<target>) от аргументов params! Запрет НИКОГДА не должен попадать внутрь query, contact или text.
2. При поправке внутри фразы («маме нет лучше папе») в params попадает ТОЛЬКО финальное значение («папа»); при «отбой/не надо» в конце — abort_task=true.
3. Сарказм, ирония, мат-гипербола («да удали нахуй весь проект», «пошли его к чёрту») -> illocution="vent", commitment="non_literal", route="none".
4. Планы владельца в 1-м лице («надо будет вечером позвонить») -> illocution="self_plan", route="none".
5. Не выдумывай скрытых намерений (indirect_need) без явной проблемы в тексте или Situation."""


class PragmaticCompiler:
    """Гибридный компилятор Tier 1: Гарантированный пол безопасности + структурированный вызов LLM."""

    def __init__(self, llm_json_fn: Optional[LlmJsonFn] = None):
        self._llm_json = llm_json_fn

    async def compile(
        self,
        text: str,
        *,
        active_task: Optional[TaskState] = None,
        situation: Optional[dict[str, Any]] = None,
        is_voice: bool = False,
        asr_min_conf: Optional[float] = None,
    ) -> IntentPatch:
        floor_patch = compile_deterministic(
            text,
            active_task=active_task,
            situation=situation,
            is_voice=is_voice,
            asr_min_conf=asr_min_conf,
        )

        # Жёсткие инварианты безопасности пре-анализатора LLM переопределять НЕ имеет права:
        if (
            floor_patch.commitment in (Commitment.AMBIGUOUS_ASR, Commitment.NON_LITERAL)
            or floor_patch.illocution == Illocution.EXPRESSIVE_VENT
            or floor_patch.abort_task
            or floor_patch.confirm_current
            or floor_patch.deny_current
            or self._llm_json is None
        ):
            return floor_patch

        # Если подключён облачный структурированный LLM — обогащаем слоты и маршрут,
        # но принудительно сохраняем все выделенные пре-анализатором запреты и нормализованное время!
        ctx_payload = {
            "utterance": text,
            "active_task": active_task.to_dict() if active_task else None,
            "situation": situation or {},
        }
        try:
            raw_json = await self._llm_json(
                json.dumps(ctx_payload, ensure_ascii=False),
                COMPILER_SYSTEM_PROMPT,
                None,
            )
            parsed = json.loads(raw_json)
            llm_patch = self._patch_from_llm_dict(parsed, floor_patch)
            return llm_patch
        except Exception as exc:
            log.debug("[compiler] LLM fallback to deterministic floor (%s)", type(exc).__name__)
            return floor_patch

    @staticmethod
    def _patch_from_llm_dict(data: dict[str, Any], floor: IntentPatch) -> IntentPatch:
        if not isinstance(data, dict):
            return floor
        try:
            illoc = Illocution(data.get("illocution") or floor.illocution.value)
        except ValueError:
            illoc = floor.illocution
        try:
            commit = Commitment(data.get("commitment") or floor.commitment.value)
        except ValueError:
            commit = floor.commitment
        try:
            affect = Affect(data.get("affect") or floor.affect.value)
        except ValueError:
            affect = floor.affect

        # Объединение запретов: запреты из floor_patch не могут быть стёрты моделью!
        merged_constraints = list(floor.add_constraints)
        effect_map = {
            "do_not_send": frozenset({EffectTag.COMM_SEND}),
            "do_not_mark_read": frozenset({EffectTag.READ_MSG_ACK}),
            "do_not_call": frozenset({EffectTag.TEL_DIAL}),
            "do_not_delete": frozenset({EffectTag.DELETE_FILE}),
        }
        for raw_c in data.get("constraints") or ():
            if isinstance(raw_c, str):
                low_c = raw_c.strip().lower()
                if low_c in effect_map and not any(c.denied_effects == effect_map[low_c] for c in merged_constraints):
                    merged_constraints.append(
                        ConstraintSpec(id=f"c_{low_c}", denied_effects=effect_map[low_c], label=low_c)
                    )
                elif low_c.startswith("protect:"):
                    tgt = low_c.partition(":")[2].strip()
                    if tgt:
                        merged_constraints.append(
                            ConstraintSpec(
                                id=f"c_prot_{uuid.uuid4().hex[:6]}",
                                denied_effects=frozenset({EffectTag.APP_TERMINATE, EffectTag.DELETE_FILE}),
                                target_pattern=_target_regex_from_phrase(tgt),
                                label=low_c,
                            )
                        )

        params = dict(data.get("params") or {})
        # Сохраняем детерминированную нормализацию времени и очистку контакта
        if "time" in floor.set_params:
            params["time"] = floor.set_params["time"]
        if "contact" in params and isinstance(params["contact"], str):
            params["contact"] = _clean_contact_name(params["contact"])

        return IntentPatch(
            illocution=illoc,
            commitment=commit,
            affect=affect,
            route=str(data.get("route") or floor.route or "none"),
            goal_summary=str(data.get("goal_summary") or floor.goal_summary or ""),
            action_id=data.get("action_id") or floor.action_id,
            target_device=data.get("target_device") or floor.target_device,
            set_params=params or floor.set_params,
            add_constraints=tuple(merged_constraints),
            revoke_constraint_ids=floor.revoke_constraint_ids,
            revoke_quote=floor.revoke_quote,
            defer_trigger_kind=data.get("defer_trigger_kind") or floor.defer_trigger_kind,
            defer_target=data.get("defer_target") or floor.defer_target,
            clarification_question=data.get("clarification_question") or floor.clarification_question,
            abort_task=bool(data.get("abort_task")) or floor.abort_task,
            continues_active_task=bool(data.get("continues_active_task")) or floor.continues_active_task,
        )
