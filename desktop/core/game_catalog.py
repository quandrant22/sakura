"""desktop.core.game_catalog — сканер библиотек лаунчеров Windows и чтение PE-метаданных игр.

Объединяет установленные игры из:
  Steam, Epic Games, GOG Galaxy, Battle.net, EA App / Origin, Ubisoft Connect,
  Riot Games, Xbox / UWP (.gamingroot / XboxGames), HoYoPlay, VK Play / GameCenter.

Также извлекает читаемые названия standalone / неизвестных .exe из PE-метаданных
(ProductName / FileDescription через version.dll) с кэшированием на диске.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger("sakura.game_catalog")


@dataclass(frozen=True)
class CatalogEntry:
    title: str
    launcher: str
    install_dir: str       # нормализованный путь в нижнем регистре с завершающим \
    exe_name: str = ""     # опционально точное имя exe в нижнем регистре


def _norm_dir(p: str) -> str:
    s = os.path.normpath(p).replace("/", "\\").lower()
    return s if s.endswith("\\") else s + "\\"


def _norm_path(p: str) -> str:
    return (p or "").replace("/", "\\").lower()


# ── Чтение PE-метаданных (FileDescription / ProductName) без внешних зависимостей ──

_PE_GENERIC = frozenset({
    "", "bootstrap", "launcher", "game", "application", "client", "unrealengine",
    "unreal engine", "unity", "unityplayer", "bootstrap packaged game",
    "microsoft® windows® operating system", "windows", "nwjs", "electron",
})


def read_pe_metadata(exe_path: str) -> dict[str, str]:
    """Извлечь ProductName и FileDescription из PE-заголовка Windows .exe через version.dll."""
    if os.name != "nt" or not exe_path or not os.path.isfile(exe_path):
        return {}
    try:
        version_dll = ctypes.windll.version
        size = version_dll.GetFileVersionInfoSizeW(exe_path, None)
        if not size:
            return {}
        buf = ctypes.create_string_buffer(size)
        if not version_dll.GetFileVersionInfoW(exe_path, 0, size, buf):
            return {}

        lptr = ctypes.c_void_p()
        llen = ctypes.c_uint()
        langs: list[tuple[int, int]] = []
        if version_dll.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(lptr), ctypes.byref(llen)):
            if lptr.value and llen.value >= 4:
                arr = (ctypes.c_uint16 * (llen.value // 2)).from_address(lptr.value)
                for i in range(0, len(arr) - 1, 2):
                    langs.append((int(arr[i]), int(arr[i + 1])))
        if not langs:
            langs = [(0x0409, 0x04B0), (0x0419, 0x04B0), (0x0409, 0x04E4)]

        out: dict[str, str] = {}
        for field in ("ProductName", "FileDescription", "CompanyName"):
            for lang, cp in langs:
                sub = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\{field}"
                vptr = ctypes.c_void_p()
                vlen = ctypes.c_uint()
                if version_dll.VerQueryValueW(buf, sub, ctypes.byref(vptr), ctypes.byref(vlen)):
                    if vptr.value and vlen.value > 0:
                        val = ctypes.wstring_at(vptr.value).strip()
                        if val:
                            out[field] = val
                            break
        return out
    except Exception:
        return {}


def best_pe_title(meta: dict[str, str]) -> str:
    """Выбрать наиболее читаемое название игры из PE-метаданных."""
    for field in ("ProductName", "FileDescription"):
        val = (meta.get(field) or "").strip()
        low = val.lower()
        if val and len(val) <= 72 and low not in _PE_GENERIC and not low.endswith(".exe"):
            return val
    return ""


# ── Сканеры лаунчеров ───────────────────────────────────────────────

def _reg_enum_subkeys(root, path: str) -> list[str]:
    if os.name != "nt":
        return []
    try:
        import winreg
        out = []
        with winreg.OpenKey(root, path) as k:
            idx = 0
            while True:
                try:
                    out.append(winreg.EnumKey(k, idx))
                    idx += 1
                except OSError:
                    break
        return out
    except Exception:
        return []


def _reg_get_str(root, path: str, name: str) -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg
        with winreg.OpenKey(root, path) as k:
            val, _ = winreg.QueryValueEx(k, name)
            return str(val).strip() if val else ""
    except Exception:
        return ""


def scan_steam() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    steam_dirs: list[str] = []
    if os.name == "nt":
        import winreg
        for root, key, val in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        ):
            p = _reg_get_str(root, key, val)
            if p and os.path.isdir(p):
                steam_dirs.append(p)
    for fallback in (r"C:\Program Files (x86)\Steam", r"C:\Steam", r"D:\Steam"):
        if os.path.isdir(fallback) and fallback not in steam_dirs:
            steam_dirs.append(fallback)

    libs: set[str] = set()
    for sd in steam_dirs:
        sa = os.path.join(sd, "steamapps")
        if os.path.isdir(sa):
            libs.add(os.path.normpath(sa))
        vdf = os.path.join(sa, "libraryfolders.vdf")
        if os.path.isfile(vdf):
            try:
                text = open(vdf, encoding="utf-8", errors="replace").read()
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    cand = os.path.join(m.group(1).replace("\\\\", "\\"), "steamapps")
                    if os.path.isdir(cand):
                        libs.add(os.path.normpath(cand))
            except OSError:
                pass
    for drive in ("C", "D", "E", "F", "G"):
        cand = f"{drive}:\\SteamLibrary\\steamapps"
        if os.path.isdir(cand):
            libs.add(os.path.normpath(cand))

    for lib in libs:
        try:
            for fn in os.listdir(lib):
                if not (fn.startswith("appmanifest_") and fn.endswith(".acf")):
                    continue
                txt = open(os.path.join(lib, fn), encoding="utf-8", errors="replace").read()
                m_name = re.search(r'"name"\s+"([^"]+)"', txt)
                m_dir = re.search(r'"installdir"\s+"([^"]+)"', txt)
                if not m_name or not m_dir:
                    continue
                name = m_name.group(1).strip()
                if "steamworks common redistributables" in name.lower() or "proton" in name.lower():
                    continue
                full_dir = os.path.join(lib, "common", m_dir.group(1).strip())
                entries.append(CatalogEntry(name, "Steam", _norm_dir(full_dir)))
        except OSError:
            pass
    return entries


def scan_epic() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    mdir = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"),
                        "Epic", "EpicGamesLauncher", "Data", "Manifests")
    if not os.path.isdir(mdir):
        return entries
    try:
        for fn in os.listdir(mdir):
            if not fn.endswith(".item"):
                continue
            try:
                data = json.loads(open(os.path.join(mdir, fn), encoding="utf-8", errors="replace").read())
                name = str(data.get("DisplayName") or "").strip()
                loc = str(data.get("InstallLocation") or "").strip()
                exe = os.path.basename(str(data.get("LaunchExecutable") or "")).lower()
                if name and loc:
                    entries.append(CatalogEntry(name, "Epic Games", _norm_dir(loc), exe))
            except Exception:
                pass
    except OSError:
        pass
    return entries


def scan_gog() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    if os.name == "nt":
        import winreg
        base = r"SOFTWARE\WOW6432Node\GOG.com\Games"
        for sub in _reg_enum_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
            p = f"{base}\\{sub}"
            name = _reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "gameName")
            loc = _reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "path")
            exe = os.path.basename(_reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "exe")).lower()
            if name and loc:
                entries.append(CatalogEntry(name, "GOG", _norm_dir(loc), exe))
    db = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "GOG.com", "Galaxy", "storage", "galaxy-2.0.db")
    if os.path.isfile(db):
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            for row in conn.execute("SELECT title, installationPath FROM InstalledBaseProducts WHERE installationPath IS NOT NULL"):
                if row[0] and row[1]:
                    entries.append(CatalogEntry(str(row[0]).strip(), "GOG", _norm_dir(str(row[1]))))
            conn.close()
        except Exception:
            pass
    return entries


def scan_ubisoft() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    if os.name != "nt":
        return entries
    import winreg
    base = r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"
    for sub in _reg_enum_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
        loc = _reg_get_str(winreg.HKEY_LOCAL_MACHINE, f"{base}\\{sub}", "InstallDir")
        if loc:
            name = os.path.basename(os.path.normpath(loc)) or f"Ubisoft {sub}"
            entries.append(CatalogEntry(name, "Ubisoft Connect", _norm_dir(loc)))
    return entries


def scan_ea() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    if os.name != "nt":
        return entries
    import winreg
    for base in (r"SOFTWARE\WOW6432Node\EA Games", r"SOFTWARE\EA Games", r"SOFTWARE\WOW6432Node\Origin Games"):
        for sub in _reg_enum_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
            p = f"{base}\\{sub}"
            loc = _reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "Install Dir") or _reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "InstallDir")
            name = _reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "DisplayName") or sub
            if loc:
                entries.append(CatalogEntry(name, "EA App", _norm_dir(loc)))
    return entries


def scan_riot() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    prog = os.environ.get("ProgramData", r"C:\ProgramData")
    meta_root = os.path.join(prog, "Riot Games", "Metadata")
    if os.path.isdir(meta_root):
        for root_dir, _dirs, files in os.walk(meta_root):
            for fn in files:
                if not fn.endswith(".product_settings.yaml"):
                    continue
                try:
                    txt = open(os.path.join(root_dir, fn), encoding="utf-8", errors="replace").read()
                    m = re.search(r'product_install_full_path:\s*"([^"]+)"', txt)
                    if m:
                        loc = m.group(1).strip()
                        name = os.path.basename(os.path.normpath(loc)) or fn.split(".")[0]
                        entries.append(CatalogEntry(name, "Riot Games", _norm_dir(loc)))
                except OSError:
                    pass
    return entries


def scan_battlenet() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    if os.name != "nt":
        return entries
    import winreg
    base = r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"
    for sub in _reg_enum_subkeys(winreg.HKEY_LOCAL_MACHINE, base):
        p = f"{base}\\{sub}"
        pub = _reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "Publisher").lower()
        if "blizzard" not in pub and "activision" not in pub:
            continue
        name = _reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "DisplayName")
        loc = _reg_get_str(winreg.HKEY_LOCAL_MACHINE, p, "InstallLocation")
        if name and loc and "battle.net" not in name.lower():
            entries.append(CatalogEntry(name, "Battle.net", _norm_dir(loc)))
    return entries


def scan_xbox() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    for drive in ("C", "D", "E", "F", "G"):
        xbox_dir = f"{drive}:\\XboxGames"
        if not os.path.isdir(xbox_dir):
            continue
        try:
            for sub in os.listdir(xbox_dir):
                full = os.path.join(xbox_dir, sub)
                if os.path.isdir(full):
                    entries.append(CatalogEntry(sub, "Xbox", _norm_dir(full)))
        except OSError:
            pass
    return entries


def scan_hoyoplay_and_vkplay() -> list[CatalogEntry]:
    entries: list[CatalogEntry] = []
    if os.name == "nt":
        import winreg
        # HoYoPlay / miHoYo
        for base in (r"Software\Cognosphere\HYP", r"Software\miHoYo\HYP"):
            for sub in _reg_enum_subkeys(winreg.HKEY_CURRENT_USER, base):
                loc = _reg_get_str(winreg.HKEY_CURRENT_USER, f"{base}\\{sub}", "GameInstallPath")
                if loc:
                    name = os.path.basename(os.path.normpath(loc))
                    entries.append(CatalogEntry(name, "HoYoPlay", _norm_dir(loc)))
        # VK Play / GameCenter (Uninstall keys)
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for base in (
                r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
            ):
                for sub in _reg_enum_subkeys(root, base):
                    p = f"{base}\\{sub}"
                    pub = _reg_get_str(root, p, "Publisher").lower()
                    if "vk play" not in pub and "my.games" not in pub and "astrum" not in pub:
                        continue
                    name = _reg_get_str(root, p, "DisplayName")
                    loc = _reg_get_str(root, p, "InstallLocation")
                    if name and loc and "gamecenter" not in name.lower() and "vk play" not in name.lower():
                        entries.append(CatalogEntry(name, "VK Play", _norm_dir(loc)))
    for drive in ("C", "D", "E", "F"):
        for folder, launcher in (("HoYoPlay\\games", "HoYoPlay"), ("GamesMailRu", "VK Play"), ("VK Play", "VK Play")):
            root_p = f"{drive}:\\{folder}"
            if os.path.isdir(root_p):
                try:
                    for sub in os.listdir(root_p):
                        full = os.path.join(root_p, sub)
                        if os.path.isdir(full):
                            entries.append(CatalogEntry(sub, launcher, _norm_dir(full)))
                except OSError:
                    pass
    return entries


class GameCatalog:
    """Кэшируемый каталог игр из всех лаунчеров + PE-метаданные standalone .exe."""

    RESCAN_TTL_S = 600.0

    def __init__(self, cache_path: str | None = None):
        self._lock = threading.RLock()
        self._entries: list[CatalogEntry] = []
        self._by_dir: dict[str, CatalogEntry] = {}
        self._pe_cache: dict[str, str] = {}
        self._last_scan: float = 0.0
        self._cache_path = cache_path
        if cache_path and os.path.isfile(cache_path):
            try:
                data = json.loads(open(cache_path, encoding="utf-8").read())
                if isinstance(data, dict):
                    self._pe_cache = {str(k): str(v) for k, v in data.items()}
            except Exception:
                pass

    def refresh(self, force: bool = False) -> int:
        now = time.monotonic()
        with self._lock:
            if not force and self._entries and (now - self._last_scan) < self.RESCAN_TTL_S:
                return len(self._entries)
        found: list[CatalogEntry] = []
        for fn in (
            scan_steam, scan_epic, scan_gog, scan_ubisoft, scan_ea,
            scan_riot, scan_battlenet, scan_xbox, scan_hoyoplay_and_vkplay,
        ):
            try:
                found.extend(fn())
            except Exception as e:
                log.debug("[game_catalog] ошибка %s: %s", fn.__name__, e)
        # Сортируем от самых длинных путей к коротким для точного prefix-матчинга
        by_dir: dict[str, CatalogEntry] = {}
        for e in found:
            if e.install_dir not in by_dir:
                by_dir[e.install_dir] = e
        ordered = sorted(by_dir.values(), key=lambda x: len(x.install_dir), reverse=True)
        with self._lock:
            self._entries = ordered
            self._by_dir = by_dir
            self._last_scan = time.monotonic()
        log.info("[game_catalog] проиндексировано %d игр из лаунчеров", len(ordered))
        return len(ordered)

    def match_path(self, exe_path: str) -> Optional[CatalogEntry]:
        if not exe_path:
            return None
        low = _norm_path(exe_path)
        with self._lock:
            if not self._entries and self._last_scan == 0.0:
                pass
            entries = list(self._entries)
        for e in entries:
            if low.startswith(e.install_dir):
                return e
        return None

    def pe_title(self, exe_path: str) -> str:
        if not exe_path:
            return ""
        low = _norm_path(exe_path)
        with self._lock:
            if low in self._pe_cache:
                return self._pe_cache[low]
        title = best_pe_title(read_pe_metadata(exe_path))
        with self._lock:
            self._pe_cache[low] = title
            if self._cache_path:
                try:
                    os.makedirs(os.path.dirname(self._cache_path) or ".", exist_ok=True)
                    tmp = self._cache_path + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(self._pe_cache, f, ensure_ascii=False, indent=1)
                    os.replace(tmp, self._cache_path)
                except OSError:
                    pass
        return title


_DEFAULT_CATALOG: GameCatalog | None = None
_DEFAULT_LOCK = threading.Lock()


def get_game_catalog() -> GameCatalog:
    global _DEFAULT_CATALOG
    with _DEFAULT_LOCK:
        if _DEFAULT_CATALOG is None:
            from desktop.core import config
            _DEFAULT_CATALOG = GameCatalog(os.path.join(config.DATA_DIR, "game_pe_cache.json"))
        return _DEFAULT_CATALOG
