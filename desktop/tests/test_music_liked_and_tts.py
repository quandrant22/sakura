"""Тесты исправления запуска музыки («Мне нравится»), длинного TTS без обрывов и озвучки списков."""
import asyncio
from types import SimpleNamespace

from desktop.core.media.router import MediaRouter
from desktop.core.media.service import MediaService
from desktop.core.media.yandex_cache import YandexCache
from modules import tts_server
from sakura_core.speech_format import normalize_lists_and_markdown_for_tts, prepare_for_tts


def test_music_play_routes_to_builtin_liked_never_external(tmp_path):
    # 1. Роутер: при yandex_on=True и пустом/остановленном плеере НИКОГДА не external
    router = MediaRouter()
    router.yandex_on = True

    r_play = router.plan("music.play", "")
    assert r_play is not None and r_play.target == "builtin" and r_play.cmd == "ym" and r_play.arg == "liked_tracks"

    r_play2 = router.plan("music:play", "")
    assert r_play2 is not None and r_play2.target == "builtin" and r_play2.cmd == "ym" and r_play2.arg == "liked_tracks"

    r_toggle = router.plan("music.play_pause", "")
    assert r_toggle is not None and r_toggle.target == "builtin" and r_toggle.cmd == "ym" and r_toggle.arg == "liked_tracks"

    # Если трек на паузе — снимает с паузы во встроенном плеере
    router.update("music", status="paused", title="Song")
    r_resume = router.plan("music.play", "")
    assert r_resume is not None and r_resume.target == "builtin" and r_resume.cmd == "play"

    # 2. Полный цикл MediaService: «Включи музыку» берёт треки из локального SQLite-кэша «Мне нравится»
    emitted = []

    class FakeSettings(dict):
        def items(self):
            return dict(self)

        def set(self, k, v):
            self[k] = v

    remote_liked_calls = []
    fake_yandex = SimpleNamespace(
        enabled=True,
        _token="tok",
        liked=lambda: remote_liked_calls.append(1) or [],
        stream_url=lambda tid, fresh=False: "http://example/mp3",
    )
    svc = MediaService(emitted.append, FakeSettings(music_yandex=True), data_dir=str(tmp_path), yandex=fake_yandex)
    svc.ym_cache.upsert_tracks([
        {"id": "ym:1", "title": "JDM бабуля", "artist": "MC", "album": "", "duration": 180.0},
        {"id": "ym:2", "title": "Numb", "artist": "Linkin Park", "album": "", "duration": 187.0},
    ])
    svc.ym_cache.replace_liked_order(["ym:1", "ym:2"])

    res = asyncio.run(svc.handle_command("music.play", ""))
    assert res is not None and res.get("ok") is True
    assert remote_liked_calls == []  # взято мгновенно из локального SQLite-кэша!
    play_cmds = [e for e in emitted if e.get("type") == "media_command" and e.get("cmd") == "ym_play"]
    assert len(play_cmds) == 1
    assert [t["title"] for t in play_cmds[0]["arg"]["tracks"]] == ["JDM бабуля", "Numb"]


def test_long_tts_chunking_and_fifo_all_chunks_played(monkeypatch):
    # Длинный текст 1800+ символов (не обрезается!)
    sentences = [f"Предложение номер {i}: подробное техническое объяснение работы локального агента Сакура." for i in range(1, 26)]
    long_text = " ".join(sentences)
    assert len(long_text) > 1800

    chunks = tts_server.chunk_text_for_tts(long_text, max_chunk_chars=420)
    assert len(chunks) >= 4
    # Ни одно предложение не потеряно и не обрезано
    reconstructed = " ".join(chunks)
    assert "Предложение номер 1:" in reconstructed
    assert "Предложение номер 25:" in reconstructed

    # Проверяем _stream_multi_stage: строгий FIFO-порядок и 100% доигрывание всех чанков
    sent_order = []

    async def fake_synth(text, emotion, on_chunk, **kw):
        await on_chunk(text.encode("utf-8"))

    async def fake_send_audio(data):
        sent_order.append(data.decode("utf-8"))

    monkeypatch.setattr(tts_server, "_live_synthesize_preferred", fake_synth)
    monkeypatch.setattr(tts_server, "_live_synthesize", fake_synth)
    monkeypatch.setattr(tts_server, "_make_audio_sender", lambda ws, dev: fake_send_audio)

    sent, played, reason = asyncio.run(
        tts_server._stream_multi_stage(chunks, None, "pc", "спокойная", 0.0)
    )
    assert reason == "completed"
    assert played == len(chunks)
    assert sent == len(chunks)
    assert sent_order == chunks


def test_numbered_lists_and_markdown_normalization_for_tts():
    src = (
        "### Итоги обновления v2.0.0\n"
        "1. **Музыка** теперь загружает `2041 трек` без лимита.\n"
        "2) Коэффициент ускорения составил 1.5 и 3.14.\n"
        "3 — Дата релиза 01.01.2027 сохранена корректно.\n"
        "10. Десятый пункт с *курсивом*.\n"
        "21. Пункт свыше двадцати.\n"
        "- Обычный маркер списка\n"
    )
    out = normalize_lists_and_markdown_for_tts(src)
    assert "Первое: Музыка теперь загружает 2041 трек без лимита." in out
    assert "Второе: Коэффициент ускорения составил 1.5 и 3.14." in out
    assert "Третье: Дата релиза 01.01.2027 сохранена корректно." in out
    assert "Десятое: Десятый пункт с курсивом." in out
    assert "Пункт 21: Пункт свыше двадцати." in out
    assert "v2.0.0" in out
    assert "**" not in out and "`" not in out and "###" not in out

    # Проверяем полную функцию prepare_for_tts (плюс даты):
    tts_ready = prepare_for_tts("1. Встреча 01.01.2027.\n2. Версия v2.0.0 с шагом 1.5.", current_year=2026)
    assert "Первое: Встреча первого января 2027 года." in tts_ready
    assert "Второе: Версия v2.0.0 с шагом 1.5." in tts_ready


def test_media_service_persists_volume_and_player_state_across_restarts(tmp_path):
    from desktop.core.media.service import DEFAULT_MUSIC_VOLUME
    from desktop.core.settings import Settings

    settings_path = str(tmp_path / "ui_settings.json")
    emitted = []

    # 1. Первый запуск — безопасный дефолт (38%, НЕ 100%)
    s1 = Settings(settings_path)
    svc1 = MediaService(emitted.append, s1, data_dir=str(tmp_path))
    snap1 = svc1.snapshot()
    assert snap1["music_volume"] == DEFAULT_MUSIC_VOLUME
    assert snap1["music_volume"] == 0.5
    assert snap1["music_muted"] is False
    assert snap1["music_shuffle"] is False
    assert snap1["music_repeat"] == "off"

    # 2. Меняем громкость, mute, shuffle, repeat — сохраняется на диск
    svc1.set("music_volume", 0.27)
    svc1.set("music_muted", True)
    svc1.set("music_shuffle", True)
    svc1.set("music_repeat", "all")

    # 3. Пересоздаём Settings и MediaService (имитация перезапуска агента)
    s2 = Settings(settings_path)
    svc2 = MediaService(emitted.append, s2, data_dir=str(tmp_path))
    snap2 = svc2.snapshot()
    assert snap2["music_volume"] == 0.27
    assert snap2["music_muted"] is True
    assert snap2["music_shuffle"] is True
    assert snap2["music_repeat"] == "all"


def test_open_app_and_autoplay_start_liked_in_builtin_player_only(tmp_path):
    """Интеграционный тест: серверная команда open.app (яндекс музыка) и music.autoplay
    запускают «Мне нравится» строго во встроенном плеере, без внешнего плеера и дублей."""
    from desktop.core.media.providers import ProviderError

    class FakeSettings(dict):
        def items(self):
            return dict(self)

        def set(self, k, v):
            self[k] = v

    liked_items = [
        {"id": "ym:10", "source": "yandex", "title": "JDM бабуля", "artist": "Svyatosha", "duration": 180},
        {"id": "ym:20", "source": "yandex", "title": "Track 2", "artist": "Artist 2", "duration": 200},
    ]
    fake_ym = SimpleNamespace(enabled=True, _token="tok", liked=lambda limit=None: liked_items)
    emitted = []
    svc = MediaService(emitted.append, FakeSettings(), yandex=fake_ym, data_dir=str(tmp_path))

    # 1) open.app (то, что шлёт сервер на «Включи музыку») -> ym_show + ym_play «Мне нравится»
    res = asyncio.run(svc.handle_command("open.app", "яндекс музыка"))
    assert res is not None and res.get("ok") is True
    cmds = [e for e in emitted if e.get("type") == "media_command"]
    assert any(c["cmd"] == "ym_show" for c in cmds)
    play_cmds = [c for c in cmds if c["cmd"] == "ym_play"]
    assert len(play_cmds) == 1
    assert len(play_cmds[0]["arg"]["tracks"]) == 2
    assert play_cmds[0]["arg"]["tracks"][0]["title"] == "JDM бабуля"

    # 2) При ошибке провайдера НЕ возвращаем None (нет отката во внешний плеер)
    def _boom(limit=None):
        raise ProviderError("сеть недоступна")

    emitted.clear()
    broken_ym = SimpleNamespace(enabled=True, _token="tok", liked=_boom)
    svc2 = MediaService(emitted.append, FakeSettings(), yandex=broken_ym, data_dir=str(tmp_path / "broken"))
    res2 = asyncio.run(svc2.handle_command("music.liked_tracks", ""))
    assert res2 is not None and res2.get("ok") is False


def test_voice_play_track_loads_full_2041_liked_queue_and_routes_all_builtin(tmp_path):
    """Голосовой запуск «Включи трек Джидиэм Бабуля» из 2041 лайкнутых треков:
    в очередь грузятся ВСЕ 2041 треков с start_index на найденном треке, а все команды
    music.* маршрутизируются строго во встроенный плеер (0 внешнего SMTC)."""
    class FakeSettings(dict):
        def items(self):
            return dict(self)

        def set(self, k, v):
            self[k] = v

    liked = [
        {"id": f"ym:{i}", "source": "yandex", "title": f"Song {i}", "artist": f"Artist {i}", "duration": 180}
        for i in range(2041)
    ]
    liked[777] = {"id": "ym:777", "source": "yandex", "title": "JDM бабуля", "artist": "Svyatosha", "duration": 195}

    emitted = []
    fake_ym = SimpleNamespace(enabled=True, _token="tok", liked=lambda limit=None: liked)
    svc = MediaService(emitted.append, FakeSettings(), yandex=fake_ym, data_dir=str(tmp_path))
    svc.ym_cache.upsert_tracks(liked)
    svc.ym_cache.replace_liked_order([t["id"] for t in liked])

    # Даже до старта воспроизведения (status=stopped) все команды music.* идут в builtin!
    for act in ("music.pause", "music.next", "music.prev", "music.volume_up", "music.volume_down", "music.mute",
                "music.shuffle", "music.repeat", "music.seek_forward"):
        r = svc.router.plan(act, "")
        assert r is not None and r.target == "builtin", f"{act} routed to {r}"

    res = asyncio.run(svc.handle_command("music.play_track", "Джидиэм Бабуля"))
    assert res is not None and res.get("ok") is True
    play_cmds = [e for e in emitted if e.get("type") == "media_command" and e.get("cmd") == "ym_play"]
    assert len(play_cmds) == 1
    arg = play_cmds[0]["arg"]
    assert len(arg["tracks"]) == 2041
    assert arg["start_index"] == 777
    assert arg["tracks"][777]["title"] == "JDM бабуля"
    assert arg.get("station") is None
    # Оптимистичный статус в роутере сразу playing
    assert svc.router.players["music"].status == "playing"


def test_ducking_excludes_electron_and_watchdog_restores_gain():
    """WindowsAudioDucker не трогает electron.exe/sakura.exe (нет двойного ducking),
    а AudioSession watchdog гарантированно возвращает громкость к 1.0."""
    import time
    from desktop.core.media.audio_session import AudioSession
    from desktop.core.platform.windows_ducking import WindowsAudioDucker

    ducker = object.__new__(WindowsAudioDucker)
    # Даже если окно Сакуры в фокусе (fg_pid == pid), WASAPI-дакер обязан вернуть None!
    assert ducker._classify_session(1234, "electron.exe", 1234, "electron.exe", set()) is None
    assert ducker._classify_session(1235, "sakura.exe", 1235, "sakura.exe", set()) is None
    # А внешнюю игру на переднем плане — корректно приглушает
    cat = ducker._classify_session(5555, "palworld-win64-shipping.exe", 5555, "palworld-win64-shipping.exe", set())
    assert cat is not None and cat[0] == "game"

    events = []
    sess = AudioSession(duck_pct=30, emit=events.append, watchdog_s=0.06)
    sess._windows_ducker = None
    try:
        sess.set_voice_state("speaking")
        assert sess.gains["music"] == 0.3
        # Имитируем потерю state=idle — watchdog обязан вернуть 1.0!
        time.sleep(0.15)
        assert sess.gains["music"] == 1.0
        assert events[-1]["type"] == "audio_duck"
        assert events[-1]["gains"]["music"] == 1.0
    finally:
        sess.close()
