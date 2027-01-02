"""desktop.core.media.yandex_cache — локальный SQLite-кэш библиотеки Яндекс.Музыки.

Хранит метаданные треков, порядок «Мне нравится» и плейлистов в WAL SQLite, чтобы
библиотека из 2000–10000+ треков открывалась мгновенно, а фоновая инкрементальная
синхронизация догружала только новые или недостающие треки.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from typing import Iterable


def _norm_id(track_id: str | int) -> str:
    s = str(track_id).strip()
    return s if s.startswith("ym:") else f"ym:{s}"


class YandexCache:
    """Thread-safe SQLite-кэш треков, лайков и плейлистов Яндекс.Музыки."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ym_tracks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    artist TEXT NOT NULL DEFAULT '',
                    album TEXT NOT NULL DEFAULT '',
                    duration REAL NOT NULL DEFAULT 0,
                    cover TEXT,
                    updated_at REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_ym_tracks_title ON ym_tracks(title);
                CREATE INDEX IF NOT EXISTS idx_ym_tracks_artist ON ym_tracks(artist);

                CREATE TABLE IF NOT EXISTS ym_liked (
                    pos INTEGER PRIMARY KEY,
                    track_id TEXT NOT NULL,
                    added_at REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_ym_liked_tid ON ym_liked(track_id);

                CREATE TABLE IF NOT EXISTS ym_playlists (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT '',
                    tracks_count INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS ym_playlist_tracks (
                    playlist_id TEXT NOT NULL,
                    pos INTEGER NOT NULL,
                    track_id TEXT NOT NULL,
                    PRIMARY KEY (playlist_id, pos)
                );
                CREATE INDEX IF NOT EXISTS idx_ym_pl_tracks_pid ON ym_playlist_tracks(playlist_id);

                CREATE TABLE IF NOT EXISTS ym_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    # ── треки ────────────────────────────────────────────────────────
    def upsert_tracks(self, tracks: Iterable[dict]) -> int:
        now = time.time()
        rows = []
        for t in tracks:
            tid = _norm_id(t.get("id", ""))
            if tid == "ym:":
                continue
            rows.append((
                tid,
                str(t.get("title") or ""),
                str(t.get("artist") or ""),
                str(t.get("album") or ""),
                float(t.get("duration") or 0.0),
                t.get("cover"),
                now,
            ))
        if not rows:
            return 0
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO ym_tracks (id, title, artist, album, duration, cover, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    artist=excluded.artist,
                    album=excluded.album,
                    duration=excluded.duration,
                    cover=excluded.cover,
                    updated_at=excluded.updated_at
                """,
                rows,
            )
            self._conn.commit()
        return len(rows)

    def present_track_ids(self, ids: Iterable[str]) -> set[str]:
        normed = [_norm_id(i) for i in ids if str(i).strip()]
        if not normed:
            return set()
        found: set[str] = set()
        with self._lock:
            # SQLite SQLITE_MAX_VARIABLE_NUMBER ~999: режем батчами по 500
            for i in range(0, len(normed), 500):
                chunk = normed[i:i + 500]
                placeholders = ",".join("?" for _ in chunk)
                cur = self._conn.execute(f"SELECT id FROM ym_tracks WHERE id IN ({placeholders})", chunk)
                found.update(row["id"] for row in cur.fetchall())
        return found

    @staticmethod
    def _row_to_track(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "source": "yandex",
            "title": row["title"],
            "artist": row["artist"],
            "album": row["album"],
            "duration": float(row["duration"] or 0.0),
            "cover": row["cover"],
        }

    # ── «Мне нравится» ───────────────────────────────────────────────
    def replace_liked_order(self, track_ids: Iterable[str]) -> int:
        now = time.time()
        rows = [(idx, _norm_id(tid), now) for idx, tid in enumerate(track_ids) if str(tid).strip()]
        with self._lock:
            self._conn.execute("DELETE FROM ym_liked")
            if rows:
                self._conn.executemany(
                    "INSERT INTO ym_liked (pos, track_id, added_at) VALUES (?, ?, ?)",
                    rows,
                )
            self._conn.commit()
        return len(rows)

    def add_liked(self, track_id: str) -> None:
        tid = _norm_id(track_id)
        with self._lock:
            exists = self._conn.execute("SELECT 1 FROM ym_liked WHERE track_id = ? LIMIT 1", (tid,)).fetchone()
            if exists:
                return
            row = self._conn.execute("SELECT MIN(pos) AS m FROM ym_liked").fetchone()
            new_pos = (int(row["m"]) - 1) if (row and row["m"] is not None) else 0
            self._conn.execute(
                "INSERT INTO ym_liked (pos, track_id, added_at) VALUES (?, ?, ?)",
                (new_pos, tid, time.time()),
            )
            self._conn.commit()

    def remove_liked(self, track_id: str) -> None:
        tid = _norm_id(track_id)
        with self._lock:
            self._conn.execute("DELETE FROM ym_liked WHERE track_id = ?", (tid,))
            self._conn.commit()

    def get_all_tracks(self) -> list[dict]:
        """Вернуть все закэшированные треки (лайки + плейлисты) для быстрого локального fuzzy-поиска."""
        with self._lock:
            cur = self._conn.execute(
                "SELECT id, title, artist, album, duration, cover FROM ym_tracks"
            )
            return [self._row_to_track(r) for r in cur.fetchall()]

    def get_liked_ids(self) -> list[str]:
        with self._lock:
            cur = self._conn.execute("SELECT track_id FROM ym_liked ORDER BY pos ASC")
            return [row["track_id"] for row in cur.fetchall()]

    def count_liked(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM ym_liked l JOIN ym_tracks t ON t.id = l.track_id"
            ).fetchone()
            return int(row["c"]) if row else 0

    def get_liked(self, offset: int = 0, limit: int | None = None, query: str = "") -> list[dict]:
        q = (query or "").strip().lower()
        with self._lock:
            if q:
                cur = self._conn.execute(
                    """
                    SELECT t.id, t.title, t.artist, t.album, t.duration, t.cover
                    FROM ym_liked l
                    JOIN ym_tracks t ON t.id = l.track_id
                    ORDER BY l.pos ASC
                    """
                )
                matched = [
                    self._row_to_track(r)
                    for r in cur.fetchall()
                    if q in (r["title"] or "").lower()
                    or q in (r["artist"] or "").lower()
                    or q in (r["album"] or "").lower()
                ]
                return matched[offset : offset + limit] if limit is not None else matched[offset:]
            sql = """
                SELECT t.id, t.title, t.artist, t.album, t.duration, t.cover
                FROM ym_liked l
                JOIN ym_tracks t ON t.id = l.track_id
                ORDER BY l.pos ASC
            """
            params: list = []
            if limit is not None:
                sql += " LIMIT ? OFFSET ?"
                params = [int(limit), max(0, int(offset))]
            elif offset > 0:
                sql += " LIMIT -1 OFFSET ?"
                params = [int(offset)]
            cur = self._conn.execute(sql, params)
            return [self._row_to_track(r) for r in cur.fetchall()]

    # ── плейлисты ────────────────────────────────────────────────────
    def replace_playlists(self, playlists: Iterable[dict]) -> int:
        now = time.time()
        rows = [
            (str(p.get("id") or ""), str(p.get("name") or ""), int(p.get("tracks") or 0), now)
            for p in playlists
            if str(p.get("id") or "")
        ]
        with self._lock:
            self._conn.execute("DELETE FROM ym_playlists")
            if rows:
                self._conn.executemany(
                    "INSERT INTO ym_playlists (id, name, tracks_count, updated_at) VALUES (?, ?, ?, ?)",
                    rows,
                )
            self._conn.commit()
        return len(rows)

    def get_playlists(self) -> list[dict]:
        with self._lock:
            cur = self._conn.execute("SELECT id, name, tracks_count FROM ym_playlists ORDER BY rowid ASC")
            return [{"id": r["id"], "name": r["name"], "tracks": int(r["tracks_count"] or 0)} for r in cur.fetchall()]

    def replace_playlist_tracks(self, playlist_id: str, track_ids: Iterable[str]) -> int:
        pid = str(playlist_id)
        rows = [(pid, idx, _norm_id(tid)) for idx, tid in enumerate(track_ids) if str(tid).strip()]
        with self._lock:
            self._conn.execute("DELETE FROM ym_playlist_tracks WHERE playlist_id = ?", (pid,))
            if rows:
                self._conn.executemany(
                    "INSERT INTO ym_playlist_tracks (playlist_id, pos, track_id) VALUES (?, ?, ?)",
                    rows,
                )
            self._conn.commit()
        return len(rows)

    def get_playlist_tracks(self, playlist_id: str, offset: int = 0, limit: int | None = None) -> list[dict]:
        pid = str(playlist_id)
        with self._lock:
            sql = """
                SELECT t.id, t.title, t.artist, t.album, t.duration, t.cover
                FROM ym_playlist_tracks pt
                JOIN ym_tracks t ON t.id = pt.track_id
                WHERE pt.playlist_id = ?
                ORDER BY pt.pos ASC
            """
            params: list = [pid]
            if limit is not None:
                sql += " LIMIT ? OFFSET ?"
                params.extend([int(limit), max(0, int(offset))])
            elif offset > 0:
                sql += " LIMIT -1 OFFSET ?"
                params.append(int(offset))
            cur = self._conn.execute(sql, params)
            return [self._row_to_track(r) for r in cur.fetchall()]

    # ── мета синхронизации ───────────────────────────────────────────
    def last_sync(self, scope: str) -> float:
        with self._lock:
            row = self._conn.execute("SELECT value FROM ym_meta WHERE key = ?", (f"sync:{scope}",)).fetchone()
            try:
                return float(row["value"]) if row else 0.0
            except Exception:
                return 0.0

    def mark_synced(self, scope: str, ts: float | None = None) -> None:
        val = str(time.time() if ts is None else ts)
        with self._lock:
            self._conn.execute(
                "INSERT INTO ym_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (f"sync:{scope}", val),
            )
            self._conn.commit()
