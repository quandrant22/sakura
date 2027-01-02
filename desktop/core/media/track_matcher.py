"""desktop.core.media.track_matcher — умный фонетико-транслитерационный и fuzzy-поиск треков.

Решает проблему голосового поиска (STT пишет английские слова и аббревиатуры кириллицей):
  «Джидиэм Бабуля»    → «JDM бабуля»
  «Линкин Парк»       → «Linkin Park»
  «Эйсап Ферг»        → «A$AP Ferg»
  «Соник Андерграунд» → «Sonic Underground»
  «Хеликоптер»        → «Helikopter»
"""
from __future__ import annotations

import difflib
import re
from typing import Iterable, Optional

_NON_ALNUM_RE = re.compile(r"[^\w\sа-яёa-z0-9]", re.I)
_SPACES_RE = re.compile(r"\s+")

# Спец-токены и известные фонетические аббревиатуры
_SPECIAL_EN_TO_RU: dict[str, tuple[str, ...]] = {
    "asap": ("эйсап", "асап"),
    "acdc": ("эйсидиси", "ацдц"),
    "jdm": ("джидиэм", "джейдиэм", "ждм"),
    "edm": ("идиэм", "едм"),
    "bts": ("битиэс", "бтс"),
    "dmx": ("диэмэкс", "дмх"),
    "bmw": ("бмв", "биэмдаблю"),
    "vip": ("виайпи", "вип"),
    "dj": ("диджей", "джей"),
    "mc": ("эмси", "мц"),
    "ost": ("ост",),
    "xxx": ("иксиксикс", "трипл икс"),
}

# Произношение отдельных латинских букв в аббревиатурах
_LETTER_SPOKEN_RU: dict[str, str] = {
    "a": "эй", "b": "би", "c": "си", "d": "ди", "e": "и", "f": "эф", "g": "джи",
    "h": "эйч", "i": "ай", "j": "джи", "k": "кей", "l": "эл", "m": "эм", "n": "эн",
    "o": "оу", "p": "пи", "q": "кью", "r": "ар", "s": "эс", "t": "ти", "u": "ю",
    "v": "ви", "w": "даблю", "x": "икс", "y": "уай", "z": "зи",
}

_LETTER_SPOKEN_RU_ALT: dict[str, str] = {
    "j": "джей", "g": "г", "a": "а", "e": "е", "x": "кс", "z": "зет", "h": "аш",
}

# Правила фонетической транслитерации EN → RU (многобуквенные сначала)
_EN_PHONETIC_RULES: tuple[tuple[str, str], ...] = (
    ("tion", "шн"), ("sion", "жн"), ("ough", "оу"), ("igh", "ай"), ("eigh", "эй"),
    ("sch", "ш"), ("tch", "ч"), ("chr", "кр"), ("ph", "ф"), ("sh", "ш"), ("ch", "ч"),
    ("th", "с"), ("ck", "к"), ("qu", "кв"), ("wh", "в"), ("wr", "р"), ("kn", "н"),
    ("oo", "у"), ("ee", "и"), ("ea", "и"), ("ou", "ау"), ("ow", "оу"), ("au", "о"),
    ("aw", "о"), ("oi", "ой"), ("oy", "ой"), ("ai", "эй"), ("ay", "эй"), ("ey", "эй"),
    ("ie", "и"), ("eu", "ю"), ("ew", "ю"), ("gh", ""), ("ng", "нг"),
)

_EN_SINGLE_RU: dict[str, str] = {
    "a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г",
    "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л", "m": "м", "n": "н",
    "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "а",
    "v": "в", "w": "в", "x": "кс", "y": "и", "z": "з",
}

_RU_TO_LATIN: dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def normalize_text(text: str) -> str:
    """Нормализовать текст: нижний регистр, ё→е, $→s (A$AP→asap), убрать пунктуацию."""
    s = (text or "").lower().replace("ё", "е")
    s = s.replace("$", "s").replace("€", "e").replace("&", " and ")
    s = s.replace("/", "").replace("-", " ").replace("_", " ")
    s = _NON_ALNUM_RE.sub(" ", s)
    return _SPACES_RE.sub(" ", s).strip()


def _is_latin_word(w: str) -> bool:
    return bool(w) and all("a" <= ch <= "z" or ch.isdigit() for ch in w) and any("a" <= ch <= "z" for ch in w)


def _is_acronym(orig_token: str, low_token: str) -> bool:
    """Является ли токен английской аббревиатурой (JDM, AC/DC, BTS, без гласных или в верхнем регистре)."""
    letters = [c for c in low_token if "a" <= c <= "z"]
    if not (2 <= len(letters) <= 5):
        return False
    vowels = set("aeiouy")
    if not any(c in vowels for c in letters):
        return True
    orig_alpha = [c for c in orig_token if c.isalpha()]
    return len(orig_alpha) >= 2 and all(c.isupper() for c in orig_alpha)


def en_word_to_ru_variants(word: str, orig_word: str = "") -> list[str]:
    """Сгенерировать фонетические русские варианты для английского слова / аббревиатуры."""
    w = word.lower()
    out: list[str] = [w]
    if w in _SPECIAL_EN_TO_RU:
        out.extend(_SPECIAL_EN_TO_RU[w])

    # Если это аббревиатура — добавляем по-буквенное произношение (JDM → джидиэм, джейдиэм, ждм)
    if _is_acronym(orig_word or word, w):
        sp1 = "".join(_LETTER_SPOKEN_RU.get(c, c) for c in w)
        sp2 = "".join(_LETTER_SPOKEN_RU_ALT.get(c, _LETTER_SPOKEN_RU.get(c, c)) for c in w)
        out.extend([sp1, sp2])

    # Фонетическая транслитерация слова EN → RU
    res = []
    i = 0
    n = len(w)
    while i < n:
        matched = False
        for src, dst in _EN_PHONETIC_RULES:
            if w.startswith(src, i):
                res.append(dst)
                i += len(src)
                matched = True
                break
        if matched:
            continue
        ch = w[i]
        nxt = w[i + 1] if i + 1 < n else ""
        if ch == "c" and nxt in ("e", "i", "y"):
            res.append("с")
        elif ch == "g" and nxt in ("e", "i", "y"):
            res.append("дж")
        elif ch == "e" and i == n - 1 and n > 2:
            pass  # немая конечная 'e' (like, time, underground)
        elif ch == "u":
            res.append("а" if i == 0 or (i + 1 < n and w[i + 1] in "nrmglst") else "у")
        else:
            res.append(_EN_SINGLE_RU.get(ch, ch))
        i += 1
    phon = "".join(res)
    if phon:
        out.append(phon)
        # Вариант с 'у' вместо 'а' для 'u' (например, underground / super)
        if "u" in w:
            out.append(phon.replace("а", "у"))
    # Убираем дубликаты, сохраняя порядок
    seen: set[str] = set()
    uniq: list[str] = []
    for v in out:
        if v and v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq


def phonetic_variants(text: str) -> list[str]:
    """Вернуть список нормализованных + фонетических (EN→RU) вариантов фразы."""
    norm = normalize_text(text)
    if not norm:
        return []
    raw_tokens = _SPACES_RE.sub(" ", (text or "").replace("/", "").replace("-", " ").replace("_", " ")).strip().split()
    tokens = norm.split()
    if not any(_is_latin_word(t) for t in tokens):
        return [norm]

    # Базовый вариант (оригинал) + до 2 фонетических склеек
    v_primary: list[str] = []
    v_alt: list[str] = []
    for idx, tok in enumerate(tokens):
        orig = raw_tokens[idx] if idx < len(raw_tokens) else tok
        if _is_latin_word(tok):
            vars_ru = en_word_to_ru_variants(tok, orig)
            # vars_ru[0] — латиница, vars_ru[1] — основной RU-вариант
            v_primary.append(vars_ru[1] if len(vars_ru) > 1 else tok)
            v_alt.append(vars_ru[2] if len(vars_ru) > 2 else (vars_ru[1] if len(vars_ru) > 1 else tok))
        else:
            v_primary.append(tok)
            v_alt.append(tok)

    out = [norm]
    p1 = " ".join(v_primary)
    p2 = " ".join(v_alt)
    if p1 not in out:
        out.append(p1)
    if p2 not in out:
        out.append(p2)
    return out


def ru_to_latin_query(query: str) -> str:
    """Транслитерация кириллического запроса в латиницу (fallback для внешнего поиска ЯМ)."""
    norm = normalize_text(query)
    if not norm:
        return ""
    # Обратные частые аббревиатуры
    rev = (
        ("джидиэм", "jdm"), ("джейдиэм", "jdm"), ("эйсидиси", "ac/dc"),
        ("эйсап", "asap"), ("асап", "asap"), ("линкин", "linkin"),
        ("андерграунд", "underground"), ("хеликоптер", "helikopter"),
    )
    s = norm
    for ru, en in rev:
        s = s.replace(ru, en)
    out = "".join(_RU_TO_LATIN.get(ch, ch) for ch in s)
    return _SPACES_RE.sub(" ", out).strip()


def _sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _token_set_score(q_tokens: list[str], c_tokens: list[str]) -> float:
    """Взвешенное потокенное сопоставление (длинные уникальные слова весят больше)."""
    if not q_tokens or not c_tokens:
        return 0.0
    total_w = 0.0
    acc = 0.0
    for qt in q_tokens:
        w = max(1.0, float(len(qt)))
        best = 0.0
        for ct in c_tokens:
            s = _sim(qt, ct)
            if s > best:
                best = s
                if best >= 0.99:
                    break
        acc += best * w
        total_w += w
    return acc / total_w if total_w > 0 else 0.0


def score_track(query: str, track: dict, *, is_liked: bool = False) -> float:
    """Оценить релевантность трека {title, artist} голосовому запросу [0.0 .. 1.0+]."""
    q_norm = normalize_text(query)
    if not q_norm:
        return 0.0
    q_tokens = q_norm.split()

    title = str(track.get("title") or "")
    artist = str(track.get("artist") or "")
    fields = [title, artist, f"{artist} {title}", f"{title} {artist}"]

    best = 0.0
    for field in fields:
        if not field.strip():
            continue
        for variant in phonetic_variants(field):
            if q_norm == variant:
                score = 1.0
            else:
                v_tokens = variant.split()
                t_score = _token_set_score(q_tokens, v_tokens)
                f_score = _sim(q_norm, variant)
                # Если запрос — подстрока варианта (например, только название без артиста)
                sub_bonus = 0.08 if (len(q_norm) >= 4 and q_norm in variant) else 0.0
                score = max(f_score, 0.78 * t_score + 0.22 * f_score) + sub_bonus
            if score > best:
                best = score

    if is_liked and best > 0.45:
        best += 0.05
    return min(1.05, best)


def find_best_tracks(
    query: str,
    tracks: Iterable[dict],
    *,
    liked_ids: Optional[set[str]] = None,
    limit: int = 5,
    min_score: float = 0.68,
) -> list[dict]:
    """Найти лучшие совпадения по локальной базе треков (с фонетикой и fuzzy)."""
    scored: list[tuple[float, dict]] = []
    lids = liked_ids or set()
    for t in tracks:
        tid = str(t.get("id") or "")
        sc = score_track(query, t, is_liked=(tid in lids))
        if sc >= min_score:
            scored.append((sc, t))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [t for _, t in scored[:limit]]
