"""desktop.core.game_detect — играет ли Мастер сейчас и во что: по процессу активного окна, не по заголовку.

Раньше игра узнавалась по ключевым словам в заголовке и по Steam: Epic, GOG, Riot, Battle.net, VK Play,
эмуляторы и всё без «игрового» заголовка проходили мимо. Теперь решает путь к exe:
  1. список Мастера: «это игра» (game_processes) и «это не игра» (game_not_processes) — главнее всего;
  2. exe лежит в папке игр лаунчера (steamapps\\common, Epic Games, GOG, Riot Games, …) или это эмулятор;
  3. окно на весь монитор без рамки + видеокарта нагружена (≥ GPU_BUSY) — похоже на игру.
Лаунчеры, оверлеи и браузеры игрой не считаются никогда.

classify() — чистая функция (тесты); foreground_game() — то же для текущего окна Windows.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Iterable, Optional

log = logging.getLogger("sakura.game_detect")

# Части пути (в нижнем регистре, с разделителями \\) — папки игр лаунчеров.
LAUNCHER_DIRS = (
    "\\steamapps\\common\\", "\\epic games\\", "\\gog galaxy\\games\\", "\\gog games\\", "\\riot games\\",
    "\\ea games\\", "\\origin games\\", "\\ubisoft game launcher\\games\\", "\\xboxgames\\",
    "\\amazon games\\library\\", "\\rockstar games\\", "\\itch\\apps\\", "\\vk play\\", "\\gamecenter\\",
    "\\lesta\\", "\\wargaming.net\\", "\\battle.net\\games\\", "\\blizzard entertainment\\",
    "\\overwatch\\", "\\world of warcraft\\", "\\diablo iv\\", "\\hearthstone\\", "\\minecraft launcher\\",
    "\\games\\",
)
KNOWN_GAMES: dict[str, str] = {
    "cs2.exe": "Counter-Strike 2",
    "csgo.exe": "Counter-Strike: Global Offensive",
    "dota2.exe": "Dota 2",
    "league of legends.exe": "League of Legends",
    "valorant.exe": "VALORANT",
    "valorant-win64-shipping.exe": "VALORANT",
    "overwatch.exe": "Overwatch 2",
    "gta5.exe": "Grand Theft Auto V",
    "gtav.exe": "Grand Theft Auto V",
    "rdr2.exe": "Red Dead Redemption 2",
    "cyberpunk2077.exe": "Cyberpunk 2077",
    "witcher3.exe": "The Witcher 3: Wild Hunt",
    "genshinimpact.exe": "Genshin Impact",
    "starrail.exe": "Honkai: Star Rail",
    "zenlesszonezero.exe": "Zenless Zone Zero",
    "minecraft.exe": "Minecraft",
    "apex.exe": "Apex Legends",
    "r5apex.exe": "Apex Legends",
    "deadlock.exe": "Deadlock",
    "rust.exe": "Rust",
    "rustclient.exe": "Rust",
    "escapefromtarkov.exe": "Escape from Tarkov",
    "warframe.x64.exe": "Warframe",
    "helldivers2.exe": "HELLDIVERS 2",
    "baldursgate3.exe": "Baldur's Gate 3",
    "bg3.exe": "Baldur's Gate 3",
    "bg3_dx11.exe": "Baldur's Gate 3",
    "eldenring.exe": "ELDEN RING",
    "starfield.exe": "Starfield",
    "terraria.exe": "Terraria",
    "stardew valley.exe": "Stardew Valley",
    "osu!.exe": "osu!",
    "worldoftanks.exe": "Мир танков",
    "palworld-win64-shipping.exe": "Palworld",
    "palworld.exe": "Palworld",
    "satisfactory-win64-shipping.exe": "Satisfactory",
    "factorygame-win64-shipping.exe": "Satisfactory",
    "rainbowsix.exe": "Rainbow Six Siege",
    "rocketleague.exe": "Rocket League",
    "tslgame.exe": "PUBG: BATTLEGROUNDS",
    "subnautica.exe": "Subnautica",
    "hollow_knight.exe": "Hollow Knight",
    "hades.exe": "Hades",
    "hades2.exe": "Hades II",
    "stalker2-win64-shipping.exe": "S.T.A.L.K.E.R. 2",
    "stalker2.exe": "S.T.A.L.K.E.R. 2",
    "b1-win64-shipping.exe": "Black Myth: Wukong",
    "darksoulsiii.exe": "Dark Souls III",
    "darksoulsremastered.exe": "Dark Souls Remastered",
    "monsterhunterworld.exe": "Monster Hunter: World",
    "monsterhunterwilds.exe": "Monster Hunter Wilds",
    "destiny2.exe": "Destiny 2",
    "fallguys_client.exe": "Fall Guys",
    "scrapmechanic.exe": "Scrap Mechanic",
    "scrap mechanic.exe": "Scrap Mechanic",
    "scrapmechanic_x64.exe": "Scrap Mechanic",
    "snowrunner.exe": "SnowRunner",
}
EMULATORS = frozenset({
    "yuzu.exe", "suyu.exe", "citron.exe", "ryujinx.exe", "rpcs3.exe", "pcsx2.exe", "pcsx2-qt.exe", "dolphin.exe",
    "retroarch.exe", "cemu.exe", "ppsspp.exe", "ppssppwindows64.exe", "xenia.exe", "xenia_canary.exe",
    "vita3k.exe", "shadps4.exe", "melonds.exe", "mgba.exe", "citra-qt.exe", "lime3ds.exe", "azahar.exe",
    "duckstation-qt-x64-releaseltcg.exe", "eden.exe",
})
# Не игры, даже если лежат в папке лаунчера или во весь экран.
NOT_GAMES = frozenset({
    "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe", "epicwebhelper.exe", "galaxyclient.exe",
    "riotclientservices.exe", "riotclientux.exe", "leagueclient.exe", "leagueclientux.exe", "battle.net.exe",
    "eadesktop.exe", "eabackgroundservice.exe", "origin.exe", "upc.exe", "ubisoftconnect.exe",
    "rockstarlauncher.exe", "gamecenter.exe", "vkplay.exe", "lgc.exe", "wgc.exe", "minecraftlauncher.exe",
    "hyp.exe", "hoyoplay.exe", "launcher.exe", "unitycrashhandler64.exe", "crashreporter.exe",
    "easyanticheat.exe", "easyanticheat_eos_setup.exe", "beservice.exe", "explorer.exe", "chrome.exe",
    "msedge.exe", "firefox.exe", "opera.exe", "browser.exe", "yandex.exe", "brave.exe", "vivaldi.exe",
    "discord.exe", "telegram.exe", "slack.exe", "teams.exe", "zoom.exe", "skype.exe",
    "obs64.exe", "obs32.exe", "streamlabs obs.exe", "vlc.exe", "mpv.exe", "potplayermini64.exe", "mpc-hc64.exe",
    "electron.exe", "sakura.exe", "code.exe", "devenv.exe", "pycharm64.exe", "idea64.exe", "webstorm64.exe",
    "rider64.exe", "clion64.exe", "goland64.exe", "cursor.exe", "windsurf.exe", "antigravity.exe",
    "windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "taskmgr.exe",
    "applicationframehost.exe", "searchhost.exe", "shellexperiencehost.exe", "lockapp.exe",
    "startmenuexperiencehost.exe", "systemsettings.exe", "textinputhost.exe", "nvidia overlay.exe",
    "rtss.exe", "msiafterburner.exe", "overwolf.exe", "gamebar.exe", "xboxapp.exe", "xboxpcapp.exe",
})
# Видеокарта занята — для запасного правила «во весь экран + нагрузка».
GPU_BUSY = 40.0
# 3D графические API и игровые движки (базовые имена DLL в нижнем регистре)
GRAPHICS_3D_DLLS = frozenset({
    "d3d11.dll", "d3d12.dll", "d3d9.dll", "vulkan-1.dll", "opengl32.dll", "dxgi.dll",
})
ENGINE_RUNTIME_DLLS = frozenset({
    "unityplayer.dll", "crysystem.dll", "fmodstudio.dll", "fmod64.dll", "physx3_x64.dll",
    "bink2w64.dll", "nvngx_dlss.dll", "amd_fidelityfx_dx12.dll", "xinput1_3.dll", "xinput1_4.dll",
    "steam_api64.dll", "steam_api.dll", "eossdk-win64-shipping.dll", "galaxy64.dll",
})
_DLL_CACHE: dict[tuple[int, float], tuple[bool, bool]] = {}


@dataclass(frozen=True)
class GameInfo:
    key: str          # нормализованное имя exe (ключ настроек «уровень присутствия»)
    name: str         # как называть игру вслух
    exe: str          # имя exe
    path: str = ""    # полный путь exe
    reason: str = ""  # почему решили, что это игра (для журнала и настроек)


def _norm(p: str) -> str:
    return (p or "").replace("/", "\\").lower()


def game_key(exe: str) -> str:
    return (exe or "").strip().lower()


def nice_name(exe: str, path: str = "", title: str = "", *, pe_title: str = "", catalog_title: str = "") -> str:
    """Название игры: каталог лаунчера → папка в steamapps\\common / Epic Games → PE-метаданные → заголовок → exe."""
    if catalog_title and catalog_title.strip():
        return catalog_title.strip()
    low = _norm(path)
    for d in LAUNCHER_DIRS:
        i = low.find(d)
        if i >= 0 and d != "\\games\\":
            rest = path[i + len(d):].replace("/", "\\")
            folder = rest.split("\\", 1)[0].strip()
            if folder:
                return folder
    if pe_title and pe_title.strip():
        return pe_title.strip()
    t = (title or "").strip()
    if t and len(t) <= 60:
        return t
    key = game_key(exe)
    if key in KNOWN_GAMES:
        return KNOWN_GAMES[key]
    stem = os.path.splitext(exe or "")[0]
    while True:  # Game-Win64-Shipping → Game
        cut = re.sub(r"[-_](win64|win32|x64|shipping|dx11|dx12|vulkan|client)$", "", stem, flags=re.I)
        if cut == stem:
            break
        stem = cut
    return re.sub(r"[_\-]+", " ", stem).strip() or exe


def classify(exe: str, path: str = "", title: str = "", *, fullscreen: bool = False, gpu: float | None = None,
             user_games: Iterable[str] = (), user_not_games: Iterable[str] = (),
             catalog_entry=None, pe_title: str = "",
             has_3d_api: bool = False, has_game_engine: bool = False) -> Optional[GameInfo]:
    key = game_key(exe)
    if not key:
        return None
    games = {game_key(x) for x in user_games if str(x).strip()}
    not_games = {game_key(x) for x in user_not_games if str(x).strip()}
    if key in not_games:
        return None
    cat_title = getattr(catalog_entry, "title", "") if catalog_entry is not None else ""
    cat_launcher = getattr(catalog_entry, "launcher", "") if catalog_entry is not None else ""
    if key in games:
        return GameInfo(key, nice_name(exe, path, title, pe_title=pe_title, catalog_title=cat_title),
                        exe, path, "в списке игр Мастера")
    if key in NOT_GAMES:
        return None
    if key in EMULATORS:
        return GameInfo(key, nice_name(exe, "", title, pe_title=pe_title), exe, path, "эмулятор")
    if catalog_entry is not None:
        return GameInfo(key, cat_title or nice_name(exe, path, title, pe_title=pe_title),
                        exe, path, f"библиотека {cat_launcher}")
    low = _norm(path)
    for d in LAUNCHER_DIRS:
        if d in low:
            return GameInfo(key, nice_name(exe, path, title, pe_title=pe_title),
                            exe, path, f"папка игр ({d.strip(chr(92))})")
    if key in KNOWN_GAMES:
        return GameInfo(key, KNOWN_GAMES[key], exe, path, "известная игра")
    if has_game_engine:
        return GameInfo(key, nice_name(exe, path, title, pe_title=pe_title),
                        exe, path, "игровой движок / 3D API")
    if fullscreen and has_3d_api:
        return GameInfo(key, nice_name(exe, path, title, pe_title=pe_title),
                        exe, path, "полноэкранный 3D-процесс (DirectX/Vulkan/OpenGL)")
    if fullscreen and gpu is not None and gpu >= GPU_BUSY:
        return GameInfo(key, nice_name(exe, path, title, pe_title=pe_title),
                        exe, path, "во весь экран и нагружает видеокарту")
    return None


def inspect_process_3d_apis(pid: int) -> tuple[bool, bool]:
    """Проверить загруженные 3D DLL и игровые рантаймы процесса с кэшированием по (pid, create_time)."""
    if os.name != "nt" or pid <= 0:
        return False, False
    try:
        import psutil
        proc = psutil.Process(pid)
        ckey = (pid, proc.create_time())
        cached = _DLL_CACHE.get(ckey)
        if cached is not None:
            return cached
        has_3d = False
        has_engine = False
        for m in proc.memory_maps():
            base = os.path.basename(m.path or "").lower()
            if base in GRAPHICS_3D_DLLS:
                has_3d = True
            elif base in ENGINE_RUNTIME_DLLS or base.startswith(("ue4-", "unreal")):
                has_engine = True
            if has_3d and has_engine:
                break
        if len(_DLL_CACHE) > 256:
            _DLL_CACHE.clear()
        _DLL_CACHE[ckey] = (has_3d, has_engine)
        return has_3d, has_engine
    except Exception:
        return False, False


class ForegroundWinEventWatcher:
    """Event-driven наблюдатель смены активного окна через Windows SetWinEventHook (~0% CPU)."""

    EVENT_SYSTEM_FOREGROUND = 0x0003
    WINEVENT_OUTOFCONTEXT = 0x0000

    def __init__(self, on_change):
        self._on_change = on_change
        self._thread = None
        self._tid = 0
        self._stop = False

    def start(self) -> bool:
        if os.name != "nt":
            return False
        import threading
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="fg-winevent", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop = True
        if os.name == "nt" and self._tid:
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass

    def _run(self) -> None:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            self._tid = kernel32.GetCurrentThreadId()

            WinEventProcType = ctypes.WINFUNCTYPE(
                None,
                wintypes.HANDLE,
                wintypes.DWORD,
                wintypes.HWND,
                wintypes.LONG,
                wintypes.LONG,
                wintypes.DWORD,
                wintypes.DWORD,
            )

            def _cb(_hook, _event, _hwnd, _id_obj, _id_child, _ev_tid, _ev_time):
                if not self._stop:
                    try:
                        self._on_change()
                    except Exception:
                        pass

            cb_ref = WinEventProcType(_cb)
            hook = user32.SetWinEventHook(
                self.EVENT_SYSTEM_FOREGROUND,
                self.EVENT_SYSTEM_FOREGROUND,
                0,
                cb_ref,
                0,
                0,
                self.WINEVENT_OUTOFCONTEXT,
            )
            if not hook:
                return
            msg = wintypes.MSG()
            while not self._stop and user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            user32.UnhookWinEvent(hook)
        except Exception as e:
            log.debug("[game_detect] WinEventHook остановлен: %s", e)


# ── Windows: активное окно ──────────────────────────────────────────

def _foreground() -> dict | None:
    """{hwnd, pid, title, exe, path, fullscreen, monitor} активного окна или None (не Windows)."""
    try:
        import psutil
        import win32api
        import win32con
        import win32gui
        import win32process
    except Exception:  # noqa: BLE001
        return None
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return None
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        proc = psutil.Process(pid)
        exe, path = proc.name(), proc.exe()
    except Exception:  # noqa: BLE001
        return None
    fullscreen = False
    monitor = None
    try:
        rect = win32gui.GetWindowRect(hwnd)
        hmon = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        monitor = tuple(win32api.GetMonitorInfo(hmon)["Monitor"])
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        covers = rect[0] <= monitor[0] and rect[1] <= monitor[1] and rect[2] >= monitor[2] and rect[3] >= monitor[3]
        fullscreen = covers and not (style & win32con.WS_CAPTION == win32con.WS_CAPTION)
    except Exception:  # noqa: BLE001
        pass
    return {"hwnd": hwnd, "pid": pid, "title": win32gui.GetWindowText(hwnd), "exe": exe, "path": path,
            "fullscreen": fullscreen, "monitor": monitor}


def foreground_game(user_games: Iterable[str] = (), user_not_games: Iterable[str] = (),
                    gpu: float | None = None, catalog=None) -> tuple[Optional[GameInfo], dict | None]:
    fg = _foreground()
    if not fg:
        return None, None
    key = game_key(fg["exe"])
    if catalog is None:
        try:
            from desktop.core.game_catalog import get_game_catalog
            catalog = get_game_catalog()
        except Exception:
            catalog = None
    cat_entry = catalog.match_path(fg["path"]) if catalog is not None else None
    pe_title = catalog.pe_title(fg["path"]) if (catalog is not None and key not in NOT_GAMES) else ""
    has_3d, has_engine = (False, False)
    if key not in NOT_GAMES and cat_entry is None and key not in KNOWN_GAMES and key not in EMULATORS:
        has_3d, has_engine = inspect_process_3d_apis(int(fg.get("pid") or 0))
    info = classify(
        fg["exe"], fg["path"], fg["title"],
        fullscreen=fg["fullscreen"], gpu=gpu,
        user_games=user_games, user_not_games=user_not_games,
        catalog_entry=cat_entry, pe_title=pe_title,
        has_3d_api=has_3d, has_game_engine=has_engine,
    )
    return info, fg
