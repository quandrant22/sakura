"""desktop.core.intent_router — контекстный роутер коротких команд, память последнего действия и post-STT фильтр.

Решает две задачи:
1. Кратковременная память последней выполненной системной/медиа-команды (TTL 25 с):
   уточняющие фразы вроде «не то, давай дальше», «другую», «ещё раз», «потише», «верни назад»
   гарантированно маршрутизируются в соответствующий локальный контроллер (например, music:next),
   а не уходят в общий LLM-чат по прошлой теме.
2. Постобработка распознанной речи:
   - фильтр ложных срабатываний на коротких шумах, вздохах и галлюцинациях STT;
   - базовый словарь фонетических автозамен («сокура» → «Сакура», игровые термины).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional


DEFAULT_PHONETIC_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("сокура", "Сакура"),
    ("сокуру", "Сакуру"),
    ("сакурка", "Сакура"),
    ("вал хейм", "Valheim"),
    ("элден ринг", "Elden Ring"),
    ("кибер панк", "Cyberpunk"),
    ("геншин импакт", "Genshin Impact"),
    ("дискорд", "Discord"),
    ("стим", "Steam"),
)

# Короткие шумы / вздохи / типичные пустые галлюцинации STT
_NOISE_UTTERANCES = frozenset({
    "", "а", "э", "ээ", "м", "мм", "ммм", "хм", "хмм", "кхм", "гм", "угу", "ага", "ой", "ай",
    "эм", "ну", "ок", "uh", "um", "hmm", "ah", "oh", "eh",
})

_PUNCT_RE = re.compile(r"[^\w\sа-яёa-z0-9]", re.I)


def normalize_phrase(text: str) -> str:
    s = _PUNCT_RE.sub(" ", (text or "").lower())
    return " ".join(s.split())


def is_false_trigger_text(text: str) -> bool:
    """True, если распознанный текст — одиночный шум, вздох или пустая пунктуация."""
    norm = normalize_phrase(text)
    if not norm or norm in _NOISE_UTTERANCES:
        return True
    if len(norm) <= 1:
        return True
    return False


@dataclass
class ActionRecord:
    domain: str               # "music" | "volume" | "system" | "game"
    action: str               # "next" | "prev" | "play" | "up" | "down" | ...
    params: dict[str, Any] = field(default_factory=dict)
    ts: float = 0.0


class LastActionMemory:
    """Потокобезопасная кратковременная память последней выполненной команды (TTL 15–30 с)."""

    def __init__(self, ttl_s: float = 25.0, clock=time.monotonic):
        self.ttl_s = max(5.0, float(ttl_s))
        self._clock = clock
        self._lock = threading.RLock()
        self._last: Optional[ActionRecord] = None

    def remember(self, domain: str, action: str, params: dict[str, Any] | None = None) -> None:
        with self._lock:
            self._last = ActionRecord(
                domain=str(domain).strip().lower(),
                action=str(action).strip().lower(),
                params=dict(params or {}),
                ts=self._clock(),
            )

    def remember_raw_command(self, cmd: str) -> None:
        """Разобрать и запомнить строковую команду вида 'music:next', 'volume:down', 'music_play'."""
        c = (cmd or "").strip().lower()
        if not c:
            return
        if c.startswith("music:") or c.startswith("music_"):
            act = c.split(":", 1)[1] if ":" in c else c.removeprefix("music_")
            self.remember("music", act)
        elif c.startswith("volume:") or c.startswith("volume_"):
            act = c.split(":", 1)[1] if ":" in c else c.removeprefix("volume_")
            self.remember("volume", act)
        elif c in ("next", "prev", "pause", "play", "play_pause", "like", "dislike", "wave"):
            self.remember("music", c)

    def current(self) -> Optional[ActionRecord]:
        with self._lock:
            if self._last is None:
                return None
            if (self._clock() - self._last.ts) > self.ttl_s:
                self._last = None
                return None
            return self._last

    def clear(self) -> None:
        with self._lock:
            self._last = None


# Паттерны уточняющих коротких команд
_NEXT_PHRASES = frozenset({
    "дальше", "давай дальше", "не то", "не то давай дальше", "не то дальше",
    "другую", "другой", "другой трек", "скип", "скипни", "пропусти",
    "следующий", "следующая", "следующий трек", "не нравится дальше",
})
_PREV_PHRASES = frozenset({
    "верни", "верни назад", "назад", "обратно", "предыдущий", "предыдущую", "предыдущий трек",
})
_REPEAT_PHRASES = frozenset({
    "еще раз", "ещё раз", "повтори", "сначала", "заново", "еще", "ещё",
})
_PAUSE_PHRASES = frozenset({
    "пауза", "на паузу", "стоп", "выруби", "хватит", "останови",
})
_LIKE_PHRASES = frozenset({
    "лайк", "лайкни", "нравится", "в любимое", "сохрани трек", "классный трек",
})
_VOL_DOWN_PHRASES = frozenset({
    "тише", "потише", "еще тише", "ещё тише", "чуть тише", "убавь", "сделай тише", "сделай потише",
})
_VOL_UP_PHRASES = frozenset({
    "громче", "погромче", "еще громче", "ещё громче", "чуть громче", "прибавь", "сделай громче", "сделай погромче",
})


@dataclass(frozen=True)
class RoutedIntent:
    domain: str
    action: str
    command: str              # строка команды для Agent._legacy_action / MediaService (например, "music:next")
    reply: str                # короткий локальный отклик
    reason: str


class ContextualIntentRouter:
    """Контекстный роутер коротких уточняющих команд на базе LastActionMemory."""

    def __init__(self, memory: LastActionMemory):
        self.memory = memory

    def route(self, text: str, *, media_playing: bool = False) -> Optional[RoutedIntent]:
        norm = normalize_phrase(text)
        if not norm or len(norm.split()) > 6:
            return None

        last = self.memory.current()

        # 1. Контекст последней музыкальной команды (или активно играет музыка)
        in_music = (last is not None and last.domain == "music") or media_playing
        if in_music:
            if norm in _NEXT_PHRASES:
                return RoutedIntent("music", "next", "music:next", "Переключаю дальше", "context:music_next")
            if norm in _PREV_PHRASES:
                return RoutedIntent("music", "prev", "music:prev", "Возвращаю предыдущий трек", "context:music_prev")
            if norm in _LIKE_PHRASES:
                return RoutedIntent("music", "like", "music:like", "Добавила в любимое", "context:music_like")
            if last is not None and last.domain == "music":
                if norm in _REPEAT_PHRASES:
                    if last.action == "next":
                        return RoutedIntent("music", "next", "music:next", "Ещё дальше", "context:repeat_next")
                    if last.action == "prev":
                        return RoutedIntent("music", "prev", "music:prev", "Ещё назад", "context:repeat_prev")
                    return RoutedIntent("music", "prev", "music:prev", "Запускаю сначала", "context:repeat_track")
                if norm in _PAUSE_PHRASES:
                    return RoutedIntent("music", "pause", "music:play_pause", "Ставлю на паузу", "context:music_pause")

        # 2. Контекст громкости (или явная короткая команда громкости при активной музыке/памяти)
        if norm in _VOL_DOWN_PHRASES and (last is not None or media_playing):
            return RoutedIntent("volume", "down", "volume:down", "Сделала потише", "context:volume_down")
        if norm in _VOL_UP_PHRASES and (last is not None or media_playing):
            return RoutedIntent("volume", "up", "volume:up", "Сделала погромче", "context:volume_up")

        if last is not None and last.domain == "volume":
            if norm in _REPEAT_PHRASES:
                if last.action in ("down", "quieter", "minus"):
                    return RoutedIntent("volume", "down", "volume:down", "Ещё потише", "context:repeat_vol_down")
                if last.action in ("up", "louder", "plus"):
                    return RoutedIntent("volume", "up", "volume:up", "Ещё погромче", "context:repeat_vol_up")
            if norm in _PREV_PHRASES:
                if last.action in ("down", "quieter", "minus"):
                    return RoutedIntent("volume", "up", "volume:up", "Вернула громче", "context:undo_vol_down")
                if last.action in ("up", "louder", "plus"):
                    return RoutedIntent("volume", "down", "volume:down", "Вернула тише", "context:undo_vol_up")

        return None
