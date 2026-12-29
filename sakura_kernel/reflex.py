"""sakura_kernel/reflex.py — Спинномозговой Tier 0 (<=25 рефлексов) и голосовой слой 0.5 (ASR).

Никаких регулярок со свободными хвостами и именами контактов:
  • Tier 0 принимает ТОЛЬКО точные одно-двухсловные команды без аргументов.
  • «стоп» / «отбой» / «замри» / «отставить» работают как аппаратный Kill-Switch (<2 мс),
    мгновенно повышая `TaskState.version`, переводя задачу в `ABORTED` и рассылая `task_abort`.
  • Слой 0.5 ловит фонетические подмены русской частицы «не» -> «мне»/«ну» перед R3-императивами,
    склеивает разорванные VAD-паузами реплики (`TurnCoalescer`) и держит `SpokenGraceWindow` (1.5 с).
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from sakura_kernel.state import TaskState, TaskStore

_CLEAN_PUNCT_RE = re.compile(r"^[\s.,!?;:—–\-«»\"']+|[\s.,!?;:—–\-«»\"']+$")
_WAKE_PREFIX_RE = re.compile(r"^сакура[\s,.:;!\-]*", re.IGNORECASE)

# Закрытый словарь аварийного останова (Kill-Switch)
ABORT_REFLEXES = frozenset({
    "стоп",
    "отбой",
    "отставить",
    "замри",
    "стой",
    "отмена",
    "всё отбой",
    "все отбой",
    "стоп всё",
    "стоп все",
    "ничего не делай",
})

# Закрытый словарь безопасных локальных медиа-рефлексов (R1, 0 аргументов)
MEDIA_REFLEXES: dict[str, str] = {
    "пауза": "music.play_pause",
    "продолжай": "music.play_pause",
    "тише": "volume.down",
    "потише": "volume.down",
    "сделай тише": "volume.down",
    "сделай потише": "volume.down",
    "громче": "volume.up",
    "погромче": "volume.up",
    "сделай громче": "volume.up",
    "сделай погромче": "volume.up",
    "следующий трек": "music.next",
    "предыдущий трек": "music.prev",
    "выключи звук": "volume.mute",
}


def normalize_reflex_text(text: str) -> str:
    s = _CLEAN_PUNCT_RE.sub("", (text or "").strip())
    s = _WAKE_PREFIX_RE.sub("", s)
    s = _CLEAN_PUNCT_RE.sub("", s)
    return " ".join(s.lower().split())


@dataclass(frozen=True)
class ReflexHit:
    kind: str                         # "abort" | "media"
    action_id: Optional[str] = None
    aborted_tasks: tuple[TaskState, ...] = ()


class ReflexLayer:
    """Спинномозговой уровень Tier 0 (< 1 мс)."""

    def __init__(
        self,
        store: TaskStore,
        grace_window: Optional["SpokenGraceWindow"] = None,
        on_abort_broadcast: Optional[Callable[[TaskState], None]] = None,
    ):
        self._store = store
        self._grace = grace_window
        self._on_abort = on_abort_broadcast

    def match(self, text: str, *, source_channel: str, cancel_global_on_telegram: bool = True) -> Optional[ReflexHit]:
        norm = normalize_reflex_text(text)
        if not norm:
            return None

        if norm in ABORT_REFLEXES:
            # «отбой» из Telegram или голоса убивает активные задачи и открытые grace-окна
            scope = None if (cancel_global_on_telegram and source_channel == "telegram") else source_channel
            aborted = self._store.abort_active(scope)
            if not aborted and scope is not None:
                # Если команду поставили с ПК, а «отбой» крикнули с телефона Мастера — гасим везде
                aborted = self._store.abort_active(None)
            if self._grace is not None:
                for st in aborted:
                    self._grace.cancel(st.task_id)
                self._grace.cancel_all_for_source(source_channel)
            if self._on_abort is not None:
                for st in aborted:
                    self._on_abort(st)
            return ReflexHit(kind="abort", action_id=None, aborted_tasks=tuple(aborted))

        # Медиа-рефлекс допустим ТОЛЬКО если в этом канале нет открытого вопроса/подтверждения
        if norm in MEDIA_REFLEXES:
            active = self._store.latest_for_source(source_channel)
            if active is not None and active.status.value in ("clarifying", "awaiting_confirm"):
                return None
            return ReflexHit(kind="media", action_id=MEDIA_REFLEXES[norm])

        return None


# ── Голосовой слой 0.5: Защита от фонетических ошибок ASR на частице «НЕ» ──

_R3_IMPERATIVE_STEMS = (
    r"отправ(?:ь|ьте|ляй|ляйте)"
    r"|перешл(?:и|ите)"
    r"|скин(?:ь|ьте)"
    r"|напиш(?:и|ите)"
    r"|позвон(?:и|ите)"
    r"|набер(?:и|ите)"
    r"|удал(?:и|ите|яй)"
    r"|сотр(?:и|ите)"
    r"|выключ(?:и|ите|ай)"
    r"|перезагруз(?:и|ите)"
    r"|оплат(?:и|ите)"
    r"|перевед(?:и|ите)"
)

# Паттерн 1: синтаксически аномальное «[Дат. падеж 3-го лица / имя] + мне + [императив отправки/звонка]»
# В живой речи «Васе мне отправляй отчёт» / «маме мне звони» — классическая замена безударного «не» -> «мне» в STT!
# (В отличие от нормального «отправь мне отчёт» / «мне отправь смету», где другого адресата нет.)
_DATIVE_3P_BEFORE_MNE_RE = re.compile(
    r"\b(?!сакура\b|пожалуйста\b|сейчас\b|срочно\b|только\b|просто\b|тогда\b|потом\b)"
    r"[а-яё]{3,16}(?:у|ю|е|ам|ям)\s+мне\s+(?:" + _R3_IMPERATIVE_STEMS + r")\b",
    re.IGNORECASE,
)

# Паттерн 2: «только мне/ну отправляй/удаляй/звони» — в 99% случаев это искажённое «только НЕ отправляй»!
_TOLKO_MNE_NU_RE = re.compile(
    r"\b(?:только|пока|главное)\s+(?:мне|ну)\s+(?:" + _R3_IMPERATIVE_STEMS + r")\b",
    re.IGNORECASE,
)

# Паттерн 3: любой R3-императив при низкой акустической достоверности распознавания ASR
_ANY_R3_IMPERATIVE_RE = re.compile(r"\b(?:" + _R3_IMPERATIVE_STEMS + r")\b", re.IGNORECASE)


@dataclass(frozen=True)
class NegationAnomaly:
    suspicious: bool
    reason: str = ""
    matched_span: str = ""


def detect_asr_negation_anomaly(
    text: str,
    *,
    is_voice: bool = True,
    asr_min_conf: Optional[float] = None,
    low_conf_threshold: float = 0.62,
) -> NegationAnomaly:
    """Проверить расшифровку голоса на вероятную потерю/искажение частицы «НЕ»."""
    s = (text or "").strip()
    if not s:
        return NegationAnomaly(False)

    if m := _TOLKO_MNE_NU_RE.search(s):
        return NegationAnomaly(
            True,
            reason="Вероятное искажение ASR «только не …» -> «только мне/ну …»",
            matched_span=m.group(0),
        )

    if m := _DATIVE_3P_BEFORE_MNE_RE.search(s):
        return NegationAnomaly(
            True,
            reason="Синтаксическая аномалия двойного датива («кому-то мне <глагол>» — вероятная замена «не» -> «мне»)",
            matched_span=m.group(0),
        )

    if is_voice and asr_min_conf is not None and asr_min_conf < low_conf_threshold:
        if m := _ANY_R3_IMPERATIVE_RE.search(s):
            return NegationAnomaly(
                True,
                reason=f"Низкая уверенность ASR ({asr_min_conf:.2f}) на необратимом глаголе «{m.group(0)}»",
                matched_span=m.group(0),
            )

    return NegationAnomaly(False)


# ── TurnCoalescer: склейка разорванных VAD-паузой поправок («...ой нет папе») ──

_TRAILING_CONTINUATION_RE = re.compile(
    r"^\s*(?:ой\s+нет|а\s+нет|хотя\s+нет|нет(?:\s+лучше)?|точнее|вернее|"
    r"лучше\s+|вместо\s+этого|только\s+не\b|но\s+не\b|и\s+только\s+не\b|отбой\b|стоп\b|отмена\b)",
    re.IGNORECASE,
)


@dataclass
class _RecentUtterance:
    text: str
    ts_monotonic: float


class TurnCoalescer:
    """Отслеживает быстрые догоняющие реплики голоса (<= 1.8 с после паузы VAD)."""

    def __init__(self, window_s: float = 1.8):
        self._window_s = window_s
        self._recent: dict[str, _RecentUtterance] = {}
        self._lock = threading.Lock()

    def observe(self, source_channel: str, text: str, *, now: Optional[float] = None) -> tuple[str, bool]:
        """Возвращает (эффективный_текст_или_патч, является_догоняющей_правкой)."""
        t = time.monotonic() if now is None else now
        clean = (text or "").strip()
        with self._lock:
            prev = self._recent.get(source_channel)
            is_followup_repair = bool(
                prev is not None
                and (t - prev.ts_monotonic) <= self._window_s
                and _TRAILING_CONTINUATION_RE.search(clean)
            )
            self._recent[source_channel] = _RecentUtterance(clean, t)
            return clean, is_followup_repair


class SpokenGraceWindow:
    """Акустический буфер коммита (1.5 с barge-in окно) перед необратимыми действиями в голосе.

    Пока Сакура произносит «Набираю маму...», физический пакет ACTION_CALL ждёт `wait_or_aborted`.
    Если в это окно прилетает «отбой» или правка версии («нет, папе»), `cancel(task_id)`
    мгновенно разблокирует ожидание с `committed=False` — внешний мир не затронут!
    """

    def __init__(self, default_grace_s: float = 1.5):
        self._default_grace_s = default_grace_s
        self._aborted_events: dict[str, tuple[str, asyncio.Event]] = {}
        self._lock = threading.Lock()

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            entry = self._aborted_events.get(task_id)
            if entry is not None:
                entry[1].set()
                return True
            return False

    def cancel_all_for_source(self, source_channel: str) -> int:
        count = 0
        with self._lock:
            for _, (src, ev) in list(self._aborted_events.items()):
                if src == source_channel:
                    ev.set()
                    count += 1
        return count

    async def wait_commit(
        self,
        store: TaskStore,
        task_id: str,
        expected_version: int,
        source_channel: str,
        *,
        grace_s: Optional[float] = None,
    ) -> bool:
        """Ждёт окно barge-in. Возвращает True ТОЛЬКО если задача не отменена и её версия не изменилась."""
        wait_s = self._default_grace_s if grace_s is None else grace_s
        ev = asyncio.Event()
        with self._lock:
            self._aborted_events[task_id] = (source_channel, ev)
        try:
            if wait_s > 0:
                try:
                    await asyncio.wait_for(ev.wait(), timeout=wait_s)
                    return False  # Событие взведено -> прилетел cancel/barge-in!
                except asyncio.TimeoutError:
                    pass
            # Финальная CAS-проверка состояния непосредственно перед выходом на провод
            live = store.get(task_id)
            if live is None or live.version != expected_version or live.status.value == "aborted":
                return False
            return True
        finally:
            with self._lock:
                self._aborted_events.pop(task_id, None)
