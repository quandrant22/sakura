"""desktop.core.version_provider — единый динамический провайдер версии Sakura.

Порядок определения версии:
1. В dev-среде / при наличии локального .git:
   - Последний semver-тег (vX.Y.Z) + смещение коммитов и short SHA (X.Y.Z или X.Y.Z+N.g<sha>);
   - Если тегов нет — базовая версия из файла VERSION + число коммитов и short SHA (2.0.0+<N>.g<sha>).
2. В собранной/релизной версии (без .git):
   - Чтение из desktop/version.json или корневого VERSION.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from typing import Any

_SEMVER_RE = re.compile(r"^v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)$")


def default_repo_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _run_git(repo_dir: str, *args: str, timeout: float = 3.0) -> tuple[int, str]:
    try:
        r = subprocess.run(
            ["git", "-C", repo_dir, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return r.returncode, (r.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _read_base_version(repo_dir: str) -> str:
    for rel in ("VERSION", os.path.join("desktop", "VERSION")):
        p = os.path.join(repo_dir, rel)
        if os.path.isfile(p):
            try:
                raw = open(p, encoding="utf-8").read().strip()
                if raw:
                    return raw.lstrip("v")
            except OSError:
                pass
    vjson = os.path.join(repo_dir, "desktop", "version.json")
    if os.path.isfile(vjson):
        try:
            data = json.loads(open(vjson, encoding="utf-8").read())
            if isinstance(data, dict) and data.get("version"):
                return str(data["version"]).lstrip("v")
        except (OSError, ValueError):
            pass
    return "2.0.0"


def get_version_info(repo_dir: str | None = None) -> dict[str, Any]:
    """Вернуть структурированную информацию об актуальной версии приложения."""
    root = repo_dir or default_repo_dir()
    base = _read_base_version(root)

    # Проверяем наличие .git и доступность git CLI
    git_dir = os.path.join(root, ".git")
    if os.path.exists(git_dir):
        code_sha, short_sha = _run_git(root, "rev-parse", "--short", "HEAD")
        if code_sha == 0 and short_sha:
            _, branch = _run_git(root, "rev-parse", "--abbrev-ref", "HEAD")
            _, status = _run_git(root, "status", "--porcelain")
            dirty = bool(status)

            code_tag, tag = _run_git(root, "describe", "--tags", "--abbrev=0")
            m = _SEMVER_RE.match(tag) if code_tag == 0 and tag else None
            if m:
                semver = m.group(1)
                c_cnt, cnt_str = _run_git(root, "rev-list", "--count", f"{tag}..HEAD")
                ahead = int(cnt_str) if (c_cnt == 0 and cnt_str.isdigit()) else 0
                version = semver if ahead == 0 else f"{semver}+{ahead}.g{short_sha}"
                return {
                    "version": version,
                    "base": semver,
                    "tag": tag,
                    "ahead": ahead,
                    "commit": short_sha,
                    "branch": branch or "HEAD",
                    "dirty": dirty,
                    "source": "git",
                }
            # Тегов нет — используем базовую версию из VERSION + счётчик коммитов + short SHA
            c_total, total_str = _run_git(root, "rev-list", "--count", "HEAD")
            total = int(total_str) if (c_total == 0 and total_str.isdigit()) else 0
            version = f"{base}+{total}.g{short_sha}" if total > 0 else f"{base}+g{short_sha}"
            return {
                "version": version,
                "base": base,
                "tag": None,
                "ahead": total,
                "commit": short_sha,
                "branch": branch or "HEAD",
                "dirty": dirty,
                "source": "git",
            }

    # Релизная сборка без .git: читаем desktop/version.json или VERSION
    vjson = os.path.join(root, "desktop", "version.json")
    if os.path.isfile(vjson):
        try:
            data = json.loads(open(vjson, encoding="utf-8").read())
            if isinstance(data, dict) and data.get("version"):
                return {
                    "version": str(data["version"]).lstrip("v"),
                    "base": str(data.get("base") or base),
                    "tag": data.get("tag"),
                    "ahead": int(data.get("ahead") or 0),
                    "commit": str(data.get("commit") or ""),
                    "branch": str(data.get("branch") or ""),
                    "dirty": False,
                    "source": "release_metadata",
                }
        except (OSError, ValueError):
            pass

    return {
        "version": base,
        "base": base,
        "tag": None,
        "ahead": 0,
        "commit": "",
        "branch": "",
        "dirty": False,
        "source": "version_file",
    }


def write_version_metadata(repo_dir: str | None = None) -> dict[str, Any]:
    """Сохранить снимок актуальной версии в desktop/version.json (для релизов и после update_pull)."""
    root = repo_dir or default_repo_dir()
    info = get_version_info(root)
    payload = {**info, "updated_at": time.time()}
    out_path = os.path.join(root, "desktop", "version.json")
    tmp_path = out_path + ".tmp"
    try:
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, out_path)
    except OSError:
        pass
    return info
