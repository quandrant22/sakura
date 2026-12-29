"""sakura_kernel/state_bus.py — Единая транзакционная шина состояния SQLite WAL.

Консолидирует разрозненные JSON-файлы сервера (`memory/*.json`) в единую таблицу
`state_kv` с `PRAGMA journal_mode=WAL`, in-memory кэшем по ревизиям и прозрачной
ленивой миграцией существующих JSON-файлов с диска при первом чтении.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import pathlib
import sqlite3
import threading
import time
from typing import Any, Optional

log = logging.getLogger("sakura.kernel.state_bus")


class StateBus:
    """Единое потокобезопасное KV/JSON-хранилище поверх SQLite WAL с прозрачной миграцией JSON."""

    def __init__(self, db_path: str = "memory/sakura_kernel.db"):
        self._db_path = db_path
        self._lock = threading.RLock()
        if db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(db_path)) or ".", exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._ram_cache: dict[tuple[str, str], tuple[int, Any]] = {}
        self._revision = 0
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;

                CREATE TABLE IF NOT EXISTS state_kv (
                    namespace     TEXT NOT NULL,
                    key           TEXT NOT NULL,
                    revision      INTEGER NOT NULL DEFAULT 1,
                    updated_at_ms INTEGER NOT NULL,
                    payload_json  TEXT NOT NULL,
                    PRIMARY KEY (namespace, key)
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._ram_cache.clear()
            self._conn.close()

    def get(
        self,
        namespace: str,
        key: str,
        default: Any = None,
        *,
        legacy_json_path: Optional[str] = None,
    ) -> Any:
        """Прочитать состояние из RAM/SQLite; если записи ещё нет и задан `legacy_json_path` — импортировать JSON."""
        ck = (namespace, key)
        with self._lock:
            if ck in self._ram_cache:
                return copy.deepcopy(self._ram_cache[ck][1])

            row = self._conn.execute(
                "SELECT revision, payload_json FROM state_kv WHERE namespace = ? AND key = ?",
                ck,
            ).fetchone()
            if row is not None:
                val = json.loads(row["payload_json"])
                self._ram_cache[ck] = (int(row["revision"]), val)
                return copy.deepcopy(val)

            if legacy_json_path and os.path.exists(legacy_json_path):
                try:
                    with open(legacy_json_path, "r", encoding="utf-8") as f:
                        migrated = json.load(f)
                    self.put(namespace, key, migrated)
                    log.info("[state_bus] мигрирован %s -> %s:%s", legacy_json_path, namespace, key)
                    return copy.deepcopy(migrated)
                except Exception as exc:
                    log.warning("[state_bus] не удалось мигрировать %s: %s", legacy_json_path, exc)

            return copy.deepcopy(default)

    def put(self, namespace: str, key: str, value: Any) -> int:
        """Атомарно записать JSON-сериализуемое значение и вернуть новую ревизию ключа."""
        payload = json.dumps(value, ensure_ascii=False)
        now_ms = int(time.time() * 1000)
        ck = (namespace, key)
        with self._lock:
            cur = self._conn.execute(
                "SELECT revision FROM state_kv WHERE namespace = ? AND key = ?",
                ck,
            ).fetchone()
            next_rev = (int(cur["revision"]) + 1) if cur else 1
            self._conn.execute(
                """
                INSERT INTO state_kv (namespace, key, revision, updated_at_ms, payload_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(namespace, key) DO UPDATE SET
                    revision      = excluded.revision,
                    updated_at_ms = excluded.updated_at_ms,
                    payload_json  = excluded.payload_json
                """,
                (namespace, key, next_rev, now_ms, payload),
            )
            self._conn.commit()
            self._revision += 1
            self._ram_cache[ck] = (next_rev, copy.deepcopy(value))
            return next_rev

    def delete(self, namespace: str, key: str) -> bool:
        ck = (namespace, key)
        with self._lock:
            self._ram_cache.pop(ck, None)
            cur = self._conn.execute(
                "DELETE FROM state_kv WHERE namespace = ? AND key = ?",
                ck,
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_keys(self, namespace: str) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT key FROM state_kv WHERE namespace = ? ORDER BY key",
                (namespace,),
            ).fetchall()
            return [r["key"] for r in rows]

    def import_json_directory(self, directory: str, *, namespace: str = "legacy_json") -> int:
        """Пакетно импортировать существующие *.json файлы каталога в SQLite WAL (без перезаписи более свежих ключей)."""
        p = pathlib.Path(directory)
        if not p.is_dir():
            return 0
        imported = 0
        with self._lock:
            for jf in sorted(p.glob("*.json")):
                key = jf.stem
                exists = self._conn.execute(
                    "SELECT 1 FROM state_kv WHERE namespace = ? AND key = ?",
                    (namespace, key),
                ).fetchone()
                if exists:
                    continue
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                    self.put(namespace, key, data)
                    imported += 1
                except Exception as exc:
                    log.debug("[state_bus] пропуск %s: %s", jf.name, exc)
        return imported
