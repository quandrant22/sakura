"""Тесты музыкального модуля (Этап 2): полная библиотека 2500+ треков, батчинг и SQLite-кэш."""
from types import SimpleNamespace

from desktop.core.media.providers.yandex import YandexProvider
from desktop.core.media.yandex_cache import YandexCache


def _mk_track(i: int):
    return SimpleNamespace(
        id=i,
        title=f"Трек {i}" if i % 2 == 0 else f"Song {i}",
        artists=[SimpleNamespace(name=f"Исполнитель {i % 50}")],
        albums=[SimpleNamespace(title=f"Альбом {i % 20}")],
        duration_ms=180_000 + i * 10,
        cover_uri=None,
    )


def test_yandex_cache_2500_tracks_and_search(tmp_path):
    cache = YandexCache(str(tmp_path / "yandex_cache.db"))
    try:
        tracks = [
            {
                "id": f"ym:{i}",
                "title": f"Сакура Трек {i}",
                "artist": f"Artist {i % 30}",
                "album": f"Album {i % 10}",
                "duration": 200.0,
                "cover": None,
            }
            for i in range(2500)
        ]
        assert cache.upsert_tracks(tracks) == 2500
        ids = [f"ym:{i}" for i in range(2500)]
        assert cache.replace_liked_order(ids) == 2500
        assert cache.count_liked() == 2500

        # Пагинация и полный возврат без обрезки 200
        all_liked = cache.get_liked()
        assert len(all_liked) == 2500
        assert all_liked[0]["id"] == "ym:0"
        assert all_liked[2499]["id"] == "ym:2499"

        # Проверка present_track_ids > 500 (SQLite chunking)
        present = cache.present_track_ids(ids + ["ym:99999"])
        assert len(present) == 2500
        assert "ym:99999" not in present

        # Локальный поиск по кириллице
        found = cache.get_liked(query="сакура трек 2499")
        assert [t["id"] for t in found] == ["ym:2499"]

        # Точечный add/remove
        cache.remove_liked("ym:0")
        assert cache.count_liked() == 2499
        cache.upsert_tracks([{"id": "ym:9999", "title": "New", "artist": "A", "album": "", "duration": 100.0}])
        cache.add_liked("ym:9999")
        assert cache.get_liked(limit=1)[0]["id"] == "ym:9999"
    finally:
        cache.close()


def test_yandex_provider_liked_no_200_limit_and_batched():
    calls = []

    class FakeClient:
        def users_likes_tracks(self):
            return [SimpleNamespace(track_id=str(i)) for i in range(2500)]

        def tracks(self, ids):
            calls.append(len(ids))
            return [_mk_track(int(str(tid).split(":")[0])) for tid in ids]

    p = YandexProvider("tok", enabled=True, client_factory=lambda _t: FakeClient())
    progress_steps = []
    items = p.liked(batch_size=120, on_progress=lambda done, total, _b: progress_steps.append((done, total)))

    assert len(items) == 2500
    assert len(calls) == 21  # ceil(2500 / 120)
    assert max(calls) <= 120
    assert progress_steps[-1] == (2500, 2500)


def test_yandex_provider_playlist_avoids_n_plus_1():
    fetch_calls = []
    batch_calls = []

    class FakeShort:
        def __init__(self, tid: int):
            self.track = None
            self.track_id = str(tid)

        def fetch_track(self):
            fetch_calls.append(self.track_id)
            return _mk_track(int(self.track_id))

    class FakeClient:
        def users_playlists(self, kind, owner=None):
            return SimpleNamespace(tracks=[FakeShort(i) for i in range(300)])

        def tracks(self, ids):
            batch_calls.append(len(ids))
            return [_mk_track(int(tid)) for tid in ids]

    p = YandexProvider("tok", enabled=True, client_factory=lambda _t: FakeClient())
    items = p.playlist_tracks("100:1", batch_size=120)

    assert len(items) == 300
    assert fetch_calls == []
    assert batch_calls == [120, 120, 60]
