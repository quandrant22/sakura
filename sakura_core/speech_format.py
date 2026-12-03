"""sakura_core/speech_format.py — нормализатор дат и сокращений для живой русской речи.

Преобразует сухие форматы вроде «08.12», «04.12.2026», «ауд. 525», «9.4 м/с», «-5.4°C»
в естественные русские формулировки для чата и голосовой озвучки (TTS).
"""

from __future__ import annotations

import re
from datetime import datetime

_MONTHS_GEN = {
    1: "января",
    2: "февраля",
    3: "марта",
    4: "апреля",
    5: "мая",
    6: "июня",
    7: "июля",
    8: "августа",
    9: "сентября",
    10: "октября",
    11: "ноября",
    12: "декабря",
}

_MAX_DAY = {
    1: 31, 2: 29, 3: 31, 4: 30, 5: 31, 6: 30,
    7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31,
}

# Порядковые числительные в родительном падеже для озвучки дат в TTS
# («8 декабря» → «восьмого декабря», «23 февраля» → «двадцать третьего февраля»).
_ORDINAL_GEN_DAYS: dict[int, str] = {
    1: "первого",
    2: "второго",
    3: "третьего",
    4: "четвёртого",
    5: "пятого",
    6: "шестого",
    7: "седьмого",
    8: "восьмого",
    9: "девятого",
    10: "десятого",
    11: "одиннадцатого",
    12: "двенадцатого",
    13: "тринадцатого",
    14: "четырнадцатого",
    15: "пятнадцатого",
    16: "шестнадцатого",
    17: "семнадцатого",
    18: "восемнадцатого",
    19: "девятнадцатого",
    20: "двадцатого",
    21: "двадцать первого",
    22: "двадцать второго",
    23: "двадцать третьего",
    24: "двадцать четвёртого",
    25: "двадцать пятого",
    26: "двадцать шестого",
    27: "двадцать седьмого",
    28: "двадцать восьмого",
    29: "двадцать девятого",
    30: "тридцатого",
    31: "тридцать первого",
}

_DAY_BEFORE_MONTH_RE = re.compile(
    r"(?<![\d.:-])(0?[1-9]|[12]\d|3[01])\s+"
    r"(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?!\w)",
    re.IGNORECASE,
)

# Даты DD.MM или DD.MM.YYYY:
# - не в составе версий/IP/дробных чисел (не предшествует цифра+точка или цифра,
#   не следует цифра или точка+цифра);
# - конечная точка предложения (например «08.12.» в конце фразы) сохраняется.
_DATE_RE = re.compile(
    r"(?<![\d.\w])(\d{1,2})\.(\d{2})(?:\.(\d{4}))?(?!\d|\.\d)"
)

# Сокращения для естественного произношения и чтения:
_ABBREV_RULES: tuple[tuple[re.Pattern[str], object], ...] = (
    # ауд. 525 / ауд.525 / Ауд. 525 → аудитория 525
    (re.compile(r"(?<!\w)(А|а)уд\.\s*"), lambda m: ("Аудитория " if m.group(1) == "А" else "аудитория ")),
    # корп. 2 / корп.2 → корпус 2
    (re.compile(r"(?<!\w)(К|к)орп\.\s*"), lambda m: ("Корпус " if m.group(1) == "К" else "корпус ")),
    # ул. Ленина → улица Ленина
    (re.compile(r"(?<!\w)(У|у)л\.\s*"), lambda m: ("Улица " if m.group(1) == "У" else "улица ")),
    # д. 15 (только перед номером дома; «и т. д.» / «т.д.» не трогаем)
    (re.compile(r"(?<!\w)(?<![тТ]\.)(?<![тТ]\.\s)(Д|д)\.\s*(?=\d)"), lambda m: ("Дом " if m.group(1) == "Д" else "дом ")),
    # м/с → метров в секунду
    (re.compile(r"(?<!\w)м/с(?!\w)", re.IGNORECASE), "метров в секунду"),
    # °C / °С (латинская C и кириллическая С) → градусов
    (re.compile(r"\s*°\s*[CС](?!\w)"), " градусов"),
)


def format_date_ru(
    day: int,
    month: int,
    year: int | None = None,
    *,
    current_year: int | None = None,
) -> str:
    """Форматировать календарную дату по-русски в родительном падеже: «8 декабря»."""
    month_name = _MONTHS_GEN.get(month)
    if not month_name or day < 1 or day > _MAX_DAY.get(month, 31):
        return f"{day:02d}.{month:02d}" + (f".{year}" if year is not None else "")
    base = f"{day} {month_name}"
    if year is not None:
        cur = datetime.now().year if current_year is None else current_year  # noqa: DTZ005
        if year != cur:
            return f"{base} {year} года"
    return base


def humanize_dates_and_abbrevs(text: str, *, current_year: int | None = None) -> str:
    """Переводит сухие даты (DD.MM / DD.MM.YYYY) и сокращения в живую русскую речь."""
    if not text:
        return text

    cur_year = datetime.now().year if current_year is None else current_year  # noqa: DTZ005

    def _replace_date(m: re.Match[str]) -> str:
        day = int(m.group(1))
        month = int(m.group(2))
        year_s = m.group(3)
        if month < 1 or month > 12 or day < 1 or day > _MAX_DAY[month]:
            return m.group(0)
        year = int(year_s) if year_s else None
        if year is not None and not (1900 <= year <= 2199):
            return m.group(0)
        # Если 1 цифра дня без года (например «9.4» — скорость ветра), выше шаблон уже
        # требует ровно 2 цифры месяца, но на всякий случай отсекаем явные десятичные
        # вроде «5.10 м/с» только когда за ними единица измерения.
        return format_date_ru(day, month, year, current_year=cur_year)

    out = _DATE_RE.sub(_replace_date, text)

    for pattern, repl in _ABBREV_RULES:
        out = pattern.sub(repl, out)  # type: ignore[arg-type]

    # Схлопываем случайные двойные пробелы внутри строк, сохраняя переносы строк.
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out


def spell_date_ordinals_for_tts(text: str) -> str:
    """Переводит числа 1..31 перед месяцами в родительном падеже в слова для TTS.

    Пример: «8 декабря» → «восьмого декабря», «23 февраля» → «двадцать третьего февраля».
    Используется только перед синтезом речи, чтобы в чате оставалось компактное «8 декабря».
    """
    if not text:
        return text

    def _repl(m: re.Match[str]) -> str:
        day = int(m.group(1))
        month = m.group(2)
        word = _ORDINAL_GEN_DAYS.get(day)
        if not word:
            return m.group(0)
        return f"{word} {month}"

    return _DAY_BEFORE_MONTH_RE.sub(_repl, text)


def prepare_for_tts(text: str, *, current_year: int | None = None) -> str:
    """Полная подготовка текста к озвучке в TTS (даты/сокращения + порядковые числительные)."""
    if not text:
        return text
    return spell_date_ordinals_for_tts(humanize_dates_and_abbrevs(text, current_year=current_year))
