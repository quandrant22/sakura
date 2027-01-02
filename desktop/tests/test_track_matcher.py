"""Тесты умного голосового поиска треков: фонетика, транслит EN↔RU и fuzzy (track_matcher.py)."""
import asyncio
from types import SimpleNamespace

from desktop.core.media.track_matcher import find_best_tracks, ru_to_latin_query
from desktop.core.media.yandex_cache import YandexCache
from desktop.core.media.yandex_commands import YandexCommands

SAMPLE_LIBRARY = [
    {"id": "ym:1", "title": "JDM бабуля", "artist": "MC Drift", "album": "Drift", "duration": 180.0},
    {"id": "ym:2", "title": "Numb", "artist": "Linkin Park", "album": "Meteora", "duration": 187.0},
    {"id": "ym:3", "title": "Plain Jane", "artist": "A$AP Ferg", "album": "Still Striving", "duration": 173.0},
    {"id": "ym:4", "title": "Sonic Underground", "artist": "OST", "album": "TV", "duration": 90.0},
    {"id": "ym:5", "title": "Helikopter", "artist": "Fazlija", "album": "Single", "duration": 165.0},
    {"id": "ym:6", "title": "Thunderstruck", "artist": "AC/DC", "album": "The Razors Edge", "duration": 292.0},
    {"id": "ym:7", "title": "Бабушка рядышком с дедушкой", "artist": "Классика", "album": "", "duration": 150.0},
]


def test_phonetic_and_fuzzy_track_matching_all_cases():
    liked = {t["id"] for t in SAMPLE_LIBRARY}

    # 1. «Джидиэм Бабуля» → «JDM бабуля»
    h1 = find_best_tracks("Джидиэм Бабуля", SAMPLE_LIBRARY, liked_ids=liked)
    assert h1 and h1[0]["title"] == "JDM бабуля"

    # 2. «Линкин Парк» → «Linkin Park»
    h2 = find_best_tracks("Линкин Парк", SAMPLE_LIBRARY, liked_ids=liked)
    assert h2 and h2[0]["artist"] == "Linkin Park"

    # 3. «Эйсап Ферг» → «A$AP Ferg»
    h3 = find_best_tracks("Эйсап Ферг", SAMPLE_LIBRARY, liked_ids=liked)
    assert h3 and h3[0]["artist"] == "A$AP Ferg"

    # 4. «Соник Андерграунд» → «Sonic Underground»
    h4 = find_best_tracks("Соник Андерграунд", SAMPLE_LIBRARY, liked_ids=liked)
    assert h4 and h4[0]["title"] == "Sonic Underground"

    # 5. «Хеликоптер» → «Helikopter»
    h5 = find_best_tracks("Хеликоптер", SAMPLE_LIBRARY, liked_ids=liked)
    assert h5 and h5[0]["title"] == "Helikopter"

    # 6. «Эйсидиси» → «AC/DC»
    h6 = find_best_tracks("Эйсидиси", SAMPLE_LIBRARY, liked_ids=liked)
    assert h6 and h6[0]["artist"] == "AC/DC"


def test_ru_to_latin_fallback_query():
    assert "jdm" in ru_to_latin_query("Джидиэм Бабуля")
    assert "linkin" in ru_to_latin_query("Линкин Парк")


def test_yandex_commands_searches_local_cache_first(tmp_path):
    cache = YandexCache(str(tmp_path / "ym.db"))
    try:
        cache.upsert_tracks(SAMPLE_LIBRARY)
        cache.replace_liked_order([t["id"] for t in SAMPLE_LIBRARY])

        remote_calls = []
        fake_provider = SimpleNamespace(search=lambda q, limit=1: remote_calls.append(q) or [])
        emitted = []
        fake_router = SimpleNamespace(players={"music": SimpleNamespace(status="idle", extra={})})
        yc = YandexCommands(lambda: fake_provider, emitted.append, fake_router, cache=cache)

        ok, text = asyncio.run(yc.run("play_track", "Джидиэм Бабуля"))
        assert ok is True
        assert "JDM бабуля" in text
        # Внешний поиск ЯМ вообще не понадобился!
        assert remote_calls == []
    finally:
        cache.close()
