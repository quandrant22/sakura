"""desktop.core.media.service — сборка медиа в ядре и команды локального API.

MediaService владеет медиатекой, http-сервером, диспетчером, менеджером звука и
провайдерами. Встроенные плееры живут в окне интерфейса: ядро шлёт им событие
media_command, они сообщают своё состояние командой media_state.
"""
import asyncio
import logging
import os
import sys

from desktop.core import config
from desktop.core import results as R

from .audio_session import AudioSession
from .library import MediaLibrary
from .media_server import MediaServer
from .providers import ProviderError, remote_smtc
from .providers import video as video_provider
from .providers.yandex import UNOFFICIAL_NOTE, YandexProvider
from .router import MediaRouter
from .yandex_cache import YandexCache
from .yandex_commands import YandexCommands

log = logging.getLogger("sakura.media")

DEFAULT_MUSIC_VOLUME = 0.50

MEDIA_SETTINGS = {
    "music_folders": list, "video_folders": list, "crossfade_s": float, "player_duck_pct": int,
    "youtube_mode": str, "youtube_proxy": str, "music_yandex": bool,
    "music_volume": float, "music_muted": bool, "music_shuffle": bool, "music_repeat": str,
}


class MediaService:
    def __init__(self, emit, settings, data_dir: str | None = None, yandex: YandexProvider | None = None):
        self._emit = emit
        self.settings = settings
        data_dir = data_dir or config.DATA_DIR
        self.library = MediaLibrary(os.path.join(data_dir, "media.db"))
        self.ym_cache = YandexCache(os.path.join(data_dir, "yandex_cache.db"))
        self.server = MediaServer(self.library)
        self.router = MediaRouter(volume_step=config.VOLUME_STEP)
        self.audio = AudioSession(duck_pct=self.get("player_duck_pct"), emit=emit)
        self._yandex_injected = yandex is not None
        self.yandex = yandex or YandexProvider(config.YANDEX_MUSIC_TOKEN, self.get("music_yandex"))
        self.ym = YandexCommands(lambda: self.yandex, emit, self.router, cache=self.ym_cache)
        self.server.yandex_link = lambda track_id, fresh: self.yandex.stream_url(track_id, fresh)
        self.router.yandex_on = self.yandex.enabled
        self._scan_task: asyncio.Task | None = None
        self._ym_sync_task: asyncio.Task | None = None
        self._apply_folders()

    # ── настройки ──────────────────────────────────────────────────
    def get(self, key: str):
        defaults = {"music_folders": config.MUSIC_FOLDERS, "video_folders": config.VIDEO_FOLDERS,
                    "crossfade_s": config.CROSSFADE_S, "player_duck_pct": config.PLAYER_DUCK_PCT,
                    "youtube_mode": config.YOUTUBE_MODE, "youtube_proxy": config.YOUTUBE_PROXY,
                    "music_yandex": config.MUSIC_YANDEX or (config.MUSIC_YANDEX_AUTO
                                                            and bool(config.YANDEX_MUSIC_TOKEN.strip())),
                    "music_volume": DEFAULT_MUSIC_VOLUME,
                    "music_muted": False,
                    "music_shuffle": False,
                    "music_repeat": "off"}
        v = self.settings.items().get(key)
        return defaults[key] if v is None else v

    def snapshot(self) -> dict:
        snap = {k: self.get(k) for k in MEDIA_SETTINGS}
        snap["yandex_note"] = UNOFFICIAL_NOTE
        snap["media_origin"] = self.server.origin if self.server.port else None
        return snap

    def set(self, key: str, value):
        if key not in MEDIA_SETTINGS:
            raise ValueError(key)
        typ = MEDIA_SETTINGS[key]
        if typ is list:
            value = [str(p) for p in (value or []) if str(p).strip()]
        elif typ is bool:
            value = bool(value)
        else:
            value = typ(value)
        if key == "music_volume":
            value = round(max(0.0, min(1.0, float(value))), 3)
        elif key == "music_repeat" and value not in ("off", "all", "one"):
            value = "off"
        self.settings.set(key, value)
        if hasattr(self.settings, "save"):
            try:
                self.settings.save()
            except Exception:
                pass
        if key in ("music_folders", "video_folders"):
            self._apply_folders()
        elif key == "player_duck_pct":
            self.audio.set_duck_pct(value)
        elif key == "music_yandex":
            self._yandex_injected = False
            self.yandex = YandexProvider(config.YANDEX_MUSIC_TOKEN, value)
            self.router.yandex_on = self.yandex.enabled
        return self.snapshot()

    def _sync_yandex(self):
        """Токен вставили в «Настройки → Секреты» на ходу — подхватываем без перезапуска."""
        if not self._yandex_injected:
            token, enabled = config.YANDEX_MUSIC_TOKEN.strip(), bool(self.get("music_yandex"))
            if token != self.yandex._token or (enabled and bool(token)) != self.yandex.enabled:
                self.yandex = YandexProvider(token, enabled)
        self.router.yandex_on = self.yandex.enabled

    def _apply_folders(self):
        self.library.set_folders(self.get("music_folders"), self.get("video_folders"))

    # ── жизненный цикл ─────────────────────────────────────────────
    def start(self, port: int = 0):
        self.server.start(port)

    def scan(self):
        """Фоновое сканирование с прогрессом (событие media_scan)."""
        if self._scan_task and not self._scan_task.done():
            return False
        loop = asyncio.get_running_loop()

        def progress(p):
            loop.call_soon_threadsafe(self._emit, {"type": "media_scan", "state": "running", **p})

        async def run():
            try:
                stats = await asyncio.to_thread(self.library.scan, progress)
                self._emit({"type": "media_scan", "state": "done", **stats})
            except Exception as e:
                log.exception("[media] сканирование")
                self._emit({"type": "media_scan", "state": "error", "error": str(e)})
        self._scan_task = asyncio.ensure_future(run())
        return True

    # ── связь с агентом ────────────────────────────────────────────
    def on_voice_state(self, state: str):
        self.audio.set_voice_state(state)

    def current_track(self):
        return self.router.current_track()

    def active_window_hint(self):
        return self.router.active_window_hint()

    async def handle_command(self, action: str, arg: str = ""):
        """None — не медиа или внешний путь (агент исполняет как раньше).
        Иначе (ok, detail) или готовый результат desktop.core.results."""
        self._sync_yandex()
        if action == "music.autoplay" and self.router.yandex_on:
            status = self.router.players["music"].status
            if status == "playing":
                return R.noop("Музыка уже играет")
            if status == "paused" and arg not in ("wave", "playlist_of_day"):
                self._emit({"type": "media_command", "player": "music", "cmd": "toggle", "arg": None})
                return R.done("Продолжила музыку")
        action, arg = self._yandex_alias(action, arg)
        if action == "ym.open":
            self._emit({"type": "media_command", "player": "music", "cmd": "ym_show", "arg": {"view": "home"}})
            return True, "Открыла Яндекс Музыку"
        if action == "ym.open_and_play":
            self._emit({"type": "media_command", "player": "music", "cmd": "ym_show", "arg": {"view": "liked"}})
            status = self.router.players["music"].status
            if status == "playing":
                return R.noop("Музыка уже играет")
            if status == "paused":
                self._emit({"type": "media_command", "player": "music", "cmd": "toggle", "arg": None})
                return R.done("Продолжила музыку")
            res = await self.ym.run("liked_tracks", "")
            if res is not None and res[0]:
                self.router.update("music", status="playing", source="yandex")
                return R.done(res[1])
            return True, "Открыла Яндекс Музыку"
        route = self.router.plan(action, arg)
        if route is None or route.target == "external":
            return None
        if route.cmd == "ym":
            res = await self.ym.run(route.arg, arg)
            if res is None:
                return None
            if res[0] and route.arg in (
                "play_track", "play_artist", "play_album", "play_playlist",
                "liked_tracks", "wave", "station", "similar", "chart",
                "new_releases", "playlist_of_day",
            ):
                # Оптимистично отмечаем плеер активным, чтобы мгновенные команды
                # «пауза / дальше / потише» не терялись, пока UI буферизует поток.
                self.router.update("music", status="playing", source="yandex")
            return R.done(res[1]) if res[0] else R.failed(res[1])
        if route.cmd == "now_playing":
            return True, self.router.now_playing_text(route.player)
        if route.cmd == "list_playlists":
            names = [p["name"] for p in self.library.playlists()]
            return True, ("Плейлисты: " + ", ".join(names)) if names else "Плейлистов пока нет"
        if route.cmd == "list_history":
            hist = self.library.history(5)
            return True, ("Недавно: " + "; ".join(f"{h['artist']} — {h['title']}" for h in hist)) \
                if hist else "История пуста"
        self._emit({"type": "media_command", "player": route.player, "cmd": route.cmd, "arg": route.arg})
        return True, f"{route.player}: {route.cmd}"

    def _yandex_alias(self, action: str, arg: str) -> tuple[str, str]:
        """«Включи музыку» и «открой Яндекс Музыку» — во встроенный плеер, когда он включён."""
        if not self.router.yandex_on:
            return action, arg
        if action == "music.autoplay":
            return {"liked": "music.liked_tracks", "playlist_of_day": "music.playlist_of_day",
                    "wave": "music.wave"}.get(arg, "music.liked_tracks"), ""
        is_open = action == "open.app" or action.startswith("open_app:")
        target = action.split(":", 1)[1] if action.startswith(("open_app:", "switch_to_app:")) else \
            (arg or "яндекс музыка") if action == "open.app" else \
            arg if action in ("app.switch", "app.switch_open") else None
        if target is not None:
            from desktop.core import app_launch
            if app_launch.app_key(target) == "yandex_music":
                # open.app («включи музыку» из реестра) запускает «Мне нравится» во встроенном плеере.
                return ("ym.open_and_play", "") if is_open else ("ym.open", "")
        return action, arg

    # ── команды интерфейса ─────────────────────────────────────────
    def register(self, api_command):
        for name in ("state", "library", "scan", "urls", "playlist", "history", "position", "open_url",
                     "youtube_from_browser", "youtube_to_browser", "youtube_check", "yandex", "level",
                     "settings", "external", "clear_covers", "open_external", "ymremote", "queue"):
            api_command(f"media_{name}", getattr(self, f"cmd_{name}"))

    async def cmd_state(self, msg):
        player = msg.get("player")
        if player not in ("music", "video"):
            raise ValueError("player")
        fields = {k: msg[k] for k in ("status", "source", "title", "artist", "album", "position", "duration")
                  if k in msg}
        self.router.update(player, **fields)
        if player == "music" and "ym_id" in msg:
            self.router.players["music"].extra["ym_id"] = msg["ym_id"]
            if msg.get("new_track") and msg["ym_id"]:
                self.ym.note_played(fields.get("title", ""), fields.get("artist", ""))
        if "status" in fields:
            self.audio.set_playing(player, fields["status"] == "playing")
        if fields.get("status") == "playing" and msg.get("track_id") and msg.get("new_track"):
            try:
                self.library.add_history(int(msg["track_id"]))
            except (ValueError, TypeError):
                pass
        self._emit({"type": "now_playing", "player": player, **fields})

    async def cmd_queue(self, msg):
        """Окно сообщает очередь — чтобы Сакура могла сказать, что играет дальше."""
        idx = int(msg.get("index", -1))
        if "items" in msg and msg["items"] is not None:
            items = [{"title": str(t.get("title", "")), "artist": str(t.get("artist", ""))}
                     for t in (msg.get("items") or [])]
            self.ym.set_queue(items, idx)
        else:
            # Компактное обновление индекса без пересылки тысяч треков по WS.
            self.ym.set_queue(list(self.ym.queue), idx)

    def _with_covers(self, items: list[dict]) -> list[dict]:
        # URL обложки с токеном медиасервера — интерфейс показывает её как есть.
        for it in items:
            h = it.get("cover_hash")
            it["cover"] = self.server.url(f"/cover/{h}") if h and self.server.port else None
        return items

    async def cmd_library(self, msg):
        return await self._library(msg)

    async def _library(self, msg):
        view = msg.get("view", "tracks")
        kind = "video" if msg.get("kind") == "video" else "audio"
        if view == "tracks":
            if msg.get("q"):
                items = self.library.search(str(msg["q"]), kind=kind, limit=int(msg.get("limit") or 500))
            else:
                items = self.library.tracks(kind, int(msg.get("offset") or 0), int(msg.get("limit") or 500),
                                            album=msg.get("album"), artist=msg.get("artist"))
            return {"items": self._with_covers(items), "total": self.library.count(kind)}
        if view == "albums":
            return {"items": self._with_covers(self.library.albums())}
        if view == "artists":
            return {"items": self.library.artists()}
        if view == "playlists":
            return {"items": self.library.playlists()}
        raise ValueError(f"view {view}")

    async def cmd_scan(self, msg):
        return {"started": self.scan()}

    async def cmd_urls(self, msg):
        t = self.library.get(int(msg["track_id"]))
        if not t:
            raise ValueError("нет такого трека")
        subs = [{"index": i, "label": os.path.basename(p), "src": self.server.url(f"/subtitle/{t['id']}/{i}")}
                for i, p in enumerate(self.library.subtitles(t["id"]))] if t["kind"] == "video" else []
        return {"src": self.server.url(f"/media/{t['id']}"),
                "cover": self.server.url(f"/cover/{t['cover_hash']}") if t.get("cover_hash") else None,
                "subtitles": subs, "position": self.library.get_position(t["id"]) if t["kind"] == "video" else 0,
                "siblings": [s["id"] for s in self.library.folder_siblings(t["id"])] if t["kind"] == "video" else []}

    async def cmd_playlist(self, msg):
        op = msg.get("op")
        if op == "create":
            return {"id": self.library.playlist_create(str(msg["name"]), msg.get("track_ids") or [])}
        if op == "set":
            self.library.playlist_set(int(msg["id"]), msg.get("track_ids") or [])
            return None
        if op == "delete":
            self.library.playlist_delete(int(msg["id"]))
            return None
        if op == "tracks":
            return {"items": self._with_covers(self.library.playlist_tracks(int(msg["id"])))}
        if op == "like":
            pid = next((p["id"] for p in self.library.playlists() if p["name"] == "Любимое"), None)
            if pid is None:
                pid = self.library.playlist_create("Любимое")
            ids = [t["id"] for t in self.library.playlist_tracks(pid)]
            if int(msg["track_id"]) not in ids:
                self.library.playlist_set(pid, [*ids, int(msg["track_id"])])
            return {"id": pid}
        raise ValueError(f"op {op}")

    async def cmd_history(self, msg):
        return {"items": self.library.history(int(msg.get("limit") or 50))}

    async def cmd_position(self, msg):
        self.library.set_position(int(msg["track_id"]), float(msg["position"]))

    async def cmd_open_url(self, msg):
        info = video_provider.classify_url(str(msg.get("url", "")))
        if info["kind"] == "youtube":
            info["player_url"] = self.server.player_url(info["video_id"], info["start"])
        return info

    async def cmd_youtube_from_browser(self, msg):
        ext = sys.modules.get("desktop.core.extension_server")
        if not ext or not ext.is_connected():
            raise ValueError("расширение браузера не подключено")
        info = await video_provider.take_from_browser(ext.send_command)
        info["player_url"] = self.server.player_url(info["video_id"], info["start"])
        return info

    async def cmd_youtube_to_browser(self, msg):
        url = video_provider.browser_url(str(msg["video_id"]), float(msg.get("time") or 0))
        import webbrowser
        webbrowser.open(url)
        return {"url": url}

    async def cmd_youtube_check(self, msg):
        return await asyncio.to_thread(video_provider.check_youtube, self.get("youtube_proxy"))

    async def cmd_yandex(self, msg):
        op = msg.get("op")
        y = self.yandex
        try:
            if op == "search":
                return {"items": await asyncio.to_thread(y.search, str(msg.get("q", "")))}
            if op == "liked":
                offset = int(msg.get("offset") or 0)
                limit = int(msg["limit"]) if msg.get("limit") is not None else None
                q = str(msg.get("q") or "")
                force = bool(msg.get("force"))
                cached = self.ym_cache.get_liked(offset=offset, limit=limit, query=q) if not force else []
                if cached and not self._yandex_injected:
                    self._schedule_liked_sync()
                    return {"items": cached, "total": self.ym_cache.count_liked(), "cached": True, "syncing": True}
                items = await asyncio.to_thread(self._load_and_cache_liked, limit)
                if q:
                    ql = q.lower()
                    items = [t for t in items if ql in (t.get("title") or "").lower()
                             or ql in (t.get("artist") or "").lower() or ql in (t.get("album") or "").lower()]
                if offset or limit is not None:
                    items = items[offset : offset + limit] if limit is not None else items[offset:]
                return {"items": items, "total": self.ym_cache.count_liked() or len(items), "cached": False}
            if op == "playlists":
                items = await asyncio.to_thread(y.playlists)
                self.ym_cache.replace_playlists(items)
                return {"items": items}
            if op == "playlist":
                pid = str(msg["id"])
                force = bool(msg.get("force"))
                cached = self.ym_cache.get_playlist_tracks(pid) if not force else []
                if cached and not self._yandex_injected:
                    self._schedule_playlist_sync(pid)
                    return {"items": cached, "total": len(cached), "cached": True}
                items = await asyncio.to_thread(y.playlist_tracks, pid)
                self.ym_cache.upsert_tracks(items)
                self.ym_cache.replace_playlist_tracks(pid, [t["id"] for t in items])
                self.ym_cache.mark_synced(f"playlist:{pid}")
                return {"items": items, "total": len(items), "cached": False}
            if op == "wave":
                return {"items": await asyncio.to_thread(y.wave)}
            if op == "search_all":
                return await asyncio.to_thread(y.search_all, str(msg.get("q", "")))
            if op == "artist":
                return {"items": await asyncio.to_thread(y.artist_tracks, str(msg["id"]))}
            if op == "album":
                return {"items": await asyncio.to_thread(y.album_tracks, str(msg["id"]))}
            if op == "station":
                return await asyncio.to_thread(y.station_tracks, str(msg["station"]), msg.get("after"))
            if op == "feedback":
                return {
                    "ok": await asyncio.to_thread(
                        y.station_feedback,
                        str(msg["station"]),
                        str(msg["event"]),
                        msg.get("id"),
                        float(msg.get("played") or 0),
                        msg.get("batch_id"),
                    )
                }
            if op == "stream":
                import time as _t
                tid = str(msg["id"]).removeprefix("ym:")
                fresh = bool(msg.get("fresh"))
                prefetch = bool(msg.get("prefetch"))
                if not y.enabled:
                    raise ProviderError("Яндекс.Музыка выключена (MUSIC_YANDEX=0 или нет токена)")
                if prefetch:
                    # Прогреваем прямую ссылку за ~18с до конца текущего трека (Just-in-Time).
                    await asyncio.to_thread(y.stream_url, tid, fresh)
                base = self.server.url(f"/yandex/{tid}")
                extra = f"&fresh=1&v={int(_t.time() * 1000)}" if fresh else f"&v={int(_t.time() * 1000)}"
                return {"src": f"{base}{extra}"}
            if op == "like":
                tid = str(msg["id"])
                on = bool(msg.get("on", True))
                ok = await asyncio.to_thread(y.like, tid, on)
                if ok:
                    if on:
                        self.ym_cache.add_liked(tid)
                    else:
                        self.ym_cache.remove_liked(tid)
                return {"ok": ok}
            if op == "unlike":
                tid = str(msg["id"])
                ok = await asyncio.to_thread(y.unlike, tid)
                if ok:
                    self.ym_cache.remove_liked(tid)
                return {"ok": ok}
            if op == "likes":
                return {"ids": await asyncio.to_thread(y.liked_ids)}
            if op == "lyrics":
                return {"text": await asyncio.to_thread(y.lyrics, str(msg["id"]))}
            if op == "lyrics_synced":
                return await asyncio.to_thread(y.lyrics_synced, str(msg["id"]))
            if op == "history":
                return {"items": await asyncio.to_thread(y.history, int(msg.get("limit") or 30))}
            if op == "chart":
                return {"items": await asyncio.to_thread(y.chart, int(msg.get("limit") or 50))}
            if op == "new_releases":
                return {"items": await asyncio.to_thread(y.new_releases, int(msg.get("albums") or 5))}
            if op == "playlist_of_day":
                return {"playlist": await asyncio.to_thread(y.playlist_of_day)}
            if op == "stations":
                return {"items": await asyncio.to_thread(y.stations)}
            if op == "similar":
                return {"items": await asyncio.to_thread(y.similar, str(msg["id"]))}
            if op == "wave_settings":
                ok = await asyncio.to_thread(
                    y.wave_settings,
                    str(msg.get("station") or "user:onyourwave"),
                    str(msg.get("mood_energy") or "all"),
                    str(msg.get("diversity") or "default"),
                    str(msg.get("language") or "any"),
                )
                return {"ok": ok}
        except ProviderError as e:
            from desktop.core.api.server import ApiError
            raise ApiError("yandex_unavailable", str(e)) from None
        raise ValueError(f"op {op}")

    async def cmd_level(self, msg):
        # Уровень с AnalyserNode встроенного плеера → эквалайзер главной и сфера оверлея.
        bars = [max(0.0, min(1.0, float(b))) for b in (msg.get("bars") or [])][:32]
        self._emit({"type": "audio_level", "bars": bars, "source": "builtin"})

    async def cmd_settings(self, msg):
        if "key" in msg:
            return self.set(str(msg["key"]), msg.get("value"))
        return self.snapshot()

    async def cmd_external(self, msg):
        op = msg.get("op", "now_playing")
        if op == "now_playing":
            return {"track": await remote_smtc.now_playing()}
        if op in ("play_pause", "next", "prev"):
            return {"ok": await remote_smtc.control(op)}
        raise ValueError(f"op {op}")

    async def cmd_ymremote(self, msg):
        """Панель Яндекс.Музыки (remote): op=state — снимок, иначе операция пульта."""
        from desktop.core.media.yandex_remote import YandexRemote
        remote = getattr(self, "_ym_remote", None) or YandexRemote()
        self._ym_remote = remote
        op = msg.get("op", "state")
        if op == "state":
            return await remote.state()
        return await remote.control(op, msg.get("value"))

    async def cmd_open_external(self, msg):
        """«Открыть во внешнем проигрывателе» — если контейнер/кодек не играется в окне."""
        t = self.library.get(int(msg["track_id"]))
        if not t or not self.library.is_allowed(t["path"]):
            raise ValueError("нет такого файла в медиатеке")
        from desktop.core.platform import get_platform
        return {"ok": get_platform().open_path(t["path"])}

    async def cmd_clear_covers(self, msg):
        return {"removed": self.library.clear_cover_cache()}

    # ── фоновая инкрементальная синхронизация Яндекс.Музыки ──────────
    def _load_and_cache_liked(self, limit: int | None = None) -> list[dict]:
        items = self.yandex.liked(limit=limit) if limit is not None else self.yandex.liked()
        if items:
            self.ym_cache.upsert_tracks(items)
            if limit is None:
                self.ym_cache.replace_liked_order([t["id"] for t in items])
                self.ym_cache.mark_synced("liked")
        return items

    YM_SYNC_TTL_S = 180.0

    def _schedule_liked_sync(self, force: bool = False) -> None:
        if self._ym_sync_task and not self._ym_sync_task.done():
            return
        if not force:
            import time as _t
            if (_t.time() - self.ym_cache.last_sync("liked")) < self.YM_SYNC_TTL_S:
                return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def _run():
            try:
                old_ids = self.ym_cache.get_liked_ids()
                all_ids = await asyncio.to_thread(self.yandex.liked_ids)
                if not all_ids:
                    return
                present = self.ym_cache.present_track_ids(all_ids)
                missing = [tid for tid in all_ids if tid not in present]
                changed = (all_ids != old_ids) or bool(missing)
                if changed:
                    self.ym_cache.replace_liked_order(all_ids)
                if missing:
                    self._emit({"type": "media_yandex_sync", "scope": "liked", "state": "running",
                                "loaded": len(all_ids) - len(missing), "total": len(all_ids)})

                    def _on_batch(done, total, batch):
                        self.ym_cache.upsert_tracks(batch)
                        loop.call_soon_threadsafe(
                            self._emit,
                            {"type": "media_yandex_sync", "scope": "liked", "state": "running",
                             "loaded": len(all_ids) - len(missing) + done, "total": len(all_ids)},
                        )

                    await asyncio.to_thread(self.yandex.fetch_tracks_by_ids, missing, 120, _on_batch)
                self.ym_cache.mark_synced("liked")
                self._emit({"type": "media_yandex_sync", "scope": "liked", "state": "done",
                            "total": self.ym_cache.count_liked(), "changed": changed})
            except Exception as e:
                log.debug("[media] фоновая синхронизация liked: %s", e)

        self._ym_sync_task = loop.create_task(_run())

    def _schedule_playlist_sync(self, pid: str, force: bool = False) -> None:
        if not force:
            import time as _t
            if (_t.time() - self.ym_cache.last_sync(f"playlist:{pid}")) < self.YM_SYNC_TTL_S:
                return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def _run():
            try:
                old_ids = [t["id"] for t in self.ym_cache.get_playlist_tracks(pid)]
                items = await asyncio.to_thread(self.yandex.playlist_tracks, pid)
                new_ids = [t["id"] for t in items]
                changed = new_ids != old_ids
                self.ym_cache.upsert_tracks(items)
                if changed:
                    self.ym_cache.replace_playlist_tracks(pid, new_ids)
                self.ym_cache.mark_synced(f"playlist:{pid}")
                self._emit({"type": "media_yandex_sync", "scope": f"playlist:{pid}", "state": "done",
                            "total": len(items), "changed": changed})
            except Exception as e:
                log.debug("[media] фоновая синхронизация playlist %s: %s", pid, e)

        loop.create_task(_run())
