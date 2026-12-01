"""
memory/db.py — SQLite-слой памяти Сакуры.

Схема:
  master_memory   — долгосрочная память о Мастере (мигрируется из long_term.json)
  self_memory     — самопамять Сакуры (что она помнит о себе)
  vec_master      — векторный индекс для master_memory (sqlite-vec)
  vec_self        — векторный индекс для self_memory (sqlite-vec)

Публичный интерфейс сохранён совместимым с memory.py:
  add_to_category(category, text)  — запись в master_memory
  add_to_self(text, tag)           — запись в self_memory (новое)
  get_memory_context(query)        — семантический поиск + промпт-блок
  get_self_context()               — самопамять для промпта (новое)

Векторный поиск: sqlite-vec (локально, без сетевых вызовов).
При первом запуске автоматически мигрирует long_term.json.
"""

import json
import logging
import math
import os
import sqlite3
import struct
import tempfile
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Optional

log = logging.getLogger("sakura.memory.db")

# ── In-memory кэш SQLite-результатов ────────────────────────────────
# Избегаем повторных SQL-запросов при каждом _build_system вызове.
# Инвалидируется при записи новых воспоминаний.
import time as _time

_result_cache: dict = {}
_cache_lock   = threading.Lock()
_CACHE_TTL    = 8.0   # секунд — достаточно для нескольких сообщений подряд


def _cache_get(key: str):
    with _cache_lock:
        entry = _result_cache.get(key)
        if entry and _time.monotonic() < entry[1]:
            return entry[0]
    return None


def _cache_set(key: str, value, ttl: float = _CACHE_TTL):
    with _cache_lock:
        _result_cache[key] = (value, _time.monotonic() + ttl)


def _cache_clear(prefix: str = ""):
    with _cache_lock:
        if prefix:
            for k in list(_result_cache.keys()):
                if k.startswith(prefix):
                    del _result_cache[k]
        else:
            _result_cache.clear()

# ── Пути ────────────────────────────────────────────────────────────
DB_PATH         = os.getenv("MEMORY_DB_PATH", "memory/sakura.db")
LEGACY_JSON     = "memory/long_term.json"
EMBED_DIMS      = 768
MERGE_THRESHOLD = 0.90
RETRIEVE_K      = 12
SELF_RETRIEVE_K = 5

CATEGORY_LABELS = {
    "facts":        "Факты о Мастере",
    "interests":    "Интересы и хобби",
    "preferences":  "Предпочтения",
    "achievements": "Достижения",
    "patterns":     "Привычки и паттерны",
    "events":       "События",
    "notes":        "Важные заметки",
}

_PRIORITY = ["notes", "facts", "patterns", "preferences", "interests", "events", "achievements"]

# ── Поток-безопасный пул соединений ─────────────────────────────────
_local = threading.local()
_connections: set[sqlite3.Connection] = set()
_connections_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    """Возвращает соединение для текущего потока."""
    connection = getattr(_local, "conn", None)
    with _connections_lock:
        is_open = connection in _connections if connection is not None else False
    if not is_open:
        _local.conn = _open_db()
    return _local.conn


def close() -> None:
    """Close all SQLite connections opened by this process."""
    with _connections_lock:
        connections = tuple(_connections)
        _connections.clear()
    for connection in connections:
        try:
            connection.close()
        except sqlite3.Error as error:
            log.warning("[db] SQLite close failed: %s", error)
    _local.conn = None
    _cache_clear()


def _open_db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row

    # Подключаем sqlite-vec
    try:
        import sqlite_vec
        # Загрузка расширений в sqlite3 по умолчанию запрещена («not authorized»):
        # разрешаем только на время подключения sqlite-vec.
        conn.enable_load_extension(True)
        try:
            sqlite_vec.load(conn)
        finally:
            conn.enable_load_extension(False)
    except Exception as e:
        log.warning(f"sqlite-vec недоступен: {e} — векторный поиск отключён")

    conn.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        PRAGMA foreign_keys=ON;

        CREATE TABLE IF NOT EXISTS master_memory (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            category       TEXT    NOT NULL,
            text           TEXT    NOT NULL,
            created_at     TEXT    NOT NULL DEFAULT (date('now')),
            last_access    TEXT    NOT NULL DEFAULT (date('now')),
            hits           INTEGER NOT NULL DEFAULT 0,
            pinned         INTEGER NOT NULL DEFAULT 0,   -- 1 = якорь, не вытесняется
            vec_rowid      INTEGER,                       -- ссылка на vec_master
            embedding_blob BLOB,                          -- packed float32 вектор (fallback при отсутствии sqlite-vec)
            layer          TEXT    DEFAULT 'long_term',   -- 'long_term' | 'working'
            expires_at     TEXT                            -- NULL = бессрочно, ISO datetime = рабочий слой
        );
        CREATE INDEX IF NOT EXISTS idx_mm_cat ON master_memory(category);
        CREATE INDEX IF NOT EXISTS idx_mm_pin ON master_memory(pinned DESC, hits DESC);

        CREATE TABLE IF NOT EXISTS self_memory (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            text        TEXT NOT NULL,
            tag         TEXT NOT NULL DEFAULT 'observation',
            created_at  TEXT NOT NULL DEFAULT (datetime('now')),
            vec_rowid   INTEGER
        );

        CREATE TABLE IF NOT EXISTS migrations (
            name TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
    """)

    # Виртуальные таблицы sqlite-vec (создаём только если расширение загружено)
    try:
        conn.executescript(f"""
            CREATE VIRTUAL TABLE IF NOT EXISTS vec_master
                USING vec0(embedding float[{EMBED_DIMS}]);
            CREATE VIRTUAL TABLE IF NOT EXISTS vec_self
                USING vec0(embedding float[{EMBED_DIMS}]);
        """)
    except sqlite3.OperationalError:
        pass  # sqlite-vec не загружен — работаем без векторного поиска

    conn.commit()
    try:
        conn.execute("ALTER TABLE master_memory ADD COLUMN embedding_blob BLOB")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # колонка уже существует
    with _connections_lock:
        _connections.add(conn)
    return conn


# ── Write gate (этап 6: режим 18+) ──────────────────────────────────
_WRITE_GATE_OPEN = True


def set_write_gate(open_: bool):
    """Ручной гейт записи. False → add_to_category не пишет, возвращает False."""
    global _WRITE_GATE_OPEN
    _WRITE_GATE_OPEN = open_


def write_gate_open() -> bool:
    """Третий барьер режима 18+ (I3): пока режим активен в любом канале,
    долговременная память фактов не пишется — кто бы ни вызвал запись."""
    if not _WRITE_GATE_OPEN:
        return False
    try:
        from modules.intimacy_mode import is_active
        return not is_active()
    except ImportError:
        return True


# ── Миграция схемы (layer/expires_at/embedding_blob) ─────────────────
def _migrate_schema():
    """Добавляет колонки layer/expires_at/embedding_blob если их нет."""
    conn = _conn()
    cur = conn.cursor()
    if not cur.execute("SELECT name FROM migrations WHERE name='schema_v2_layers'").fetchone():
        for stmt in (
            "ALTER TABLE master_memory ADD COLUMN layer TEXT DEFAULT 'long_term'",
            "ALTER TABLE master_memory ADD COLUMN expires_at TEXT",
        ):
            try:
                conn.execute(stmt)
            except sqlite3.OperationalError:
                pass  # колонка уже есть
        conn.commit()
        _mark_migration("schema_v2_layers")
        log.info("[db] Миграция schema_v2_layers: добавлены layer/expires_at")

    if not cur.execute("SELECT name FROM migrations WHERE name='schema_v3_embedding_blob'").fetchone():
        try:
            conn.execute("ALTER TABLE master_memory ADD COLUMN embedding_blob BLOB")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # колонка уже есть
        _mark_migration("schema_v3_embedding_blob")
        log.info("[db] Миграция schema_v3_embedding_blob: добавлена колонка embedding_blob")


# ── Векторные утилиты ────────────────────────────────────────────────

def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec] if norm else vec


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _vec_to_bytes(vec: list[float]) -> bytes:
    return struct.pack(f"{len(vec)}f", *vec)


def _bytes_to_vec(blob: bytes | memoryview | None) -> list[float]:
    if not blob:
        return []
    raw = bytes(blob)
    if len(raw) % 4 != 0:
        return []
    return list(struct.unpack(f"{len(raw) // 4}f", raw))


# ── Кэш эмбеддингов ─────────────────────────────────────────────────
# Один и тот же текст в рамках одного task_type даёт один и тот же вектор,
# а сетевой вызов Gemini Embeddings стоит 0.4-1.5 с. Раньше один сбор
# промпта платил за это дважды (забывание + противоречия в памяти).
_embed_cache: dict = {}          # (task, text) -> vec
_embed_cache_lock = threading.Lock()
_EMBED_CACHE_MAX = 64


def _embed(text: str, task: str = "RETRIEVAL_DOCUMENT") -> Optional[list[float]]:
    """Получает эмбеддинг через Gemini API. Кэшируется по (task, text)."""
    key = (task, text)
    with _embed_cache_lock:
        cached = _embed_cache.get(key)
    if cached is not None:
        return cached

    vec = _embed_remote(text, task)
    if vec is not None:
        with _embed_cache_lock:
            _embed_cache[key] = vec
            if len(_embed_cache) > _EMBED_CACHE_MAX:
                # dict помнит порядок вставки — режем самые старые
                for old in list(_embed_cache)[:len(_embed_cache) - _EMBED_CACHE_MAX]:
                    del _embed_cache[old]
    return vec


def embedding_cached(text: str, task: str = "RETRIEVAL_QUERY") -> bool:
    """Был ли embed этого текста уже посчитан (без сети)."""
    with _embed_cache_lock:
        return (task, text) in _embed_cache


def _embed_remote(text: str, task: str) -> Optional[list[float]]:
    """Сетевой вызов Gemini Embeddings (без кэша) через общий пул клиентов."""
    try:
        from config import get_active_key, mark_key_used
        from google.genai import types
        from sakura_core.llm import get_client

        key = get_active_key()
        if not key:
            return None
        client = get_client(key)
        r = client.models.embed_content(
            model="gemini-embedding-2",
            contents=text,
            config=types.EmbedContentConfig(
                output_dimensionality=EMBED_DIMS,
                task_type=task,
            ),
        )
        mark_key_used(key)
        return _normalize(list(r.embeddings[0].values))
    except Exception as e:
        log.error(f"[db] embed failed: {e}")
        return None


# ── Миграция из JSON ─────────────────────────────────────────────────

def migrate_from_json(json_path: str = LEGACY_JSON) -> int:
    """
    Мигрирует long_term.json в SQLite.
    Безопасна для повторного запуска: пропускает уже мигрированные.
    Возвращает количество перенесённых записей.
    """
    conn = _conn()
    cur = conn.cursor()

    # Проверяем — была ли миграция уже выполнена
    cur.execute("SELECT name FROM migrations WHERE name='json_v1'")
    if cur.fetchone():
        log.info("[db] Миграция json_v1 уже выполнена, пропускаю.")
        return 0

    if not os.path.exists(json_path):
        log.info(f"[db] {json_path} не найден, пропускаю миграцию.")
        _mark_migration("json_v1")
        return 0

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        log.error(f"[db] Ошибка чтения {json_path}: {e}")
        return 0

    master = data.get("master", {})
    count = 0

    for category, items in master.items():
        if not isinstance(items, list):
            continue
        for item in items:
            text = item.get("text", "").strip()
            if not text:
                continue

            vec = item.get("vec")
            created = item.get("date", str(date.today()))
            last_access = item.get("last_access", created)
            hits = item.get("hits", 0)

            # Вставляем запись
            cur.execute("""
                INSERT INTO master_memory (category, text, created_at, last_access, hits)
                VALUES (?, ?, ?, ?, ?)
            """, (category, text, created, last_access, hits))
            row_id = cur.lastrowid

            # Вставляем вектор если есть
            if vec and len(vec) == EMBED_DIMS:
                try:
                    cur.execute(
                        "INSERT INTO vec_master(rowid, embedding) VALUES (?, ?)",
                        (row_id, _vec_to_bytes(vec))
                    )
                    cur.execute(
                        "UPDATE master_memory SET vec_rowid=? WHERE id=?",
                        (row_id, row_id)
                    )
                except Exception:
                    pass  # vec таблица недоступна

            count += 1

    conn.commit()
    _mark_migration("json_v1")
    log.info(f"[db] Мигрировано {count} записей из {json_path}")
    return count


def _mark_migration(name: str):
    conn = _conn()
    conn.execute(
        "INSERT OR IGNORE INTO migrations(name) VALUES(?)", (name,)
    )
    conn.commit()


# ── Запись в master_memory ───────────────────────────────────────────

def add_to_category(category: str, text: str, layer: str = "long_term") -> bool:
    """
    Добавляет факт в категорию.
    layer: 'long_term' (бессрочно) | 'working' (TTL 7 дней).
    Семантический merge: если косинус > MERGE_THRESHOLD — обновляет hits, не дублирует.
    Возвращает True если запись добавлена, False если слита с существующей или гейт закрыт.
    """
    if not write_gate_open():
        log.warning("[db] write gate closed, rejected: %s, %d симв.", category, len(text or ""))
        return False

    text = text.strip()
    if not text or len(text) < 5:
        return False
    if category not in CATEGORY_LABELS:
        return False

    expires_at = None
    if layer == "working":
        from datetime import timedelta
        expires_at = (datetime.now() + timedelta(days=7)).isoformat()

    conn = _conn()

    # Пробуем семантический merge
    vec = _embed(text, "RETRIEVAL_DOCUMENT")
    if vec:
        similar = _find_similar_in_category(category, vec, threshold=MERGE_THRESHOLD)
        if similar:
            conn.execute("""
                UPDATE master_memory
                SET hits = hits + 1, last_access = date('now')
                WHERE id = ?
            """, (similar["id"],))
            conn.commit()
            log.debug(f"[db] Merge '{text[:40]}' → '{similar['text'][:40]}'")
            return False

    # Вытеснение если категория переполнена
    _maybe_evict(category)

    vec_blob = _vec_to_bytes(vec) if vec else None
    cur = conn.execute("""
        INSERT INTO master_memory (category, text, created_at, last_access, layer, expires_at, embedding_blob)
        VALUES (?, ?, date('now'), date('now'), ?, ?, ?)
    """, (category, text, layer, expires_at, vec_blob))
    row_id = cur.lastrowid

    if vec:
        try:
            conn.execute(
                "INSERT INTO vec_master(rowid, embedding) VALUES (?, ?)",
                (row_id, vec_blob)
            )
            conn.execute(
                "UPDATE master_memory SET vec_rowid=? WHERE id=?",
                (row_id, row_id)
            )
        except Exception as e:
            log.debug(f"[db] add_to_category: {type(e).__name__}: {e}")

    conn.commit()
    _cache_clear("mem_ctx")   # новое воспоминание — обновляем кэш
    return True


def _find_similar_in_category(
    category: str, vec: list[float], threshold: float
) -> Optional[sqlite3.Row]:
    """Ищет запись с косинусной близостью >= threshold в категории."""
    conn = _conn()
    try:
        # Используем sqlite-vec если доступен
        rows = conn.execute("""
            SELECT mm.id, mm.text, mm.hits,
                   distance
            FROM vec_master
            JOIN master_memory mm ON mm.vec_rowid = vec_master.rowid
            WHERE mm.category = ?
              AND vec_master.embedding MATCH ?
              AND k = 20
            ORDER BY distance
        """, (category, _vec_to_bytes(vec))).fetchall()

        for row in rows:
            # sqlite-vec distance = 1 - cosine → cosine = 1 - distance
            cosine = 1.0 - row["distance"]
            if cosine >= threshold:
                return row
        return None
    except Exception:
        # Fallback: линейный поиск по хранимым векторам
        return _linear_search_in_category(category, vec, threshold)


def _delete_vec_rows(conn: sqlite3.Connection, rowids: list[int]) -> None:
    """Безопасно удалить ссылки из vec_master (sqlite-vec может отсутствовать)."""
    for vrid in rowids:
        if not vrid:
            continue
        try:
            conn.execute("DELETE FROM vec_master WHERE rowid = ?", (vrid,))
        except Exception as e:
            log.debug(f"[db] delete vec row {vrid}: {type(e).__name__}: {e}")


def _linear_search_all_in_category(
    category: str, vec: list[float], threshold: float, limit: int = 5
) -> list[dict]:
    """Косинусный поиск по embedding_blob в категории (fallback при отсутствии sqlite-vec)."""
    qvec = _normalize(vec)
    if not qvec:
        return []
    conn = _conn()
    rows = conn.execute("""
        SELECT id, text, hits, embedding_blob
        FROM master_memory
        WHERE category = ?
          AND embedding_blob IS NOT NULL
          AND (expires_at IS NULL OR expires_at > datetime('now'))
    """, (category,)).fetchall()
    scored: list[tuple[float, dict]] = []
    for row in rows:
        cvec = _bytes_to_vec(row["embedding_blob"])
        if len(cvec) != len(qvec):
            continue
        cosine = _dot(qvec, _normalize(cvec))
        if cosine >= threshold:
            scored.append((cosine, {
                "id": row["id"],
                "text": row["text"],
                "hits": row["hits"],
                "cosine": cosine,
            }))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:limit]]


def _linear_search_in_category(
    category: str, vec: list[float], threshold: float
) -> Optional[dict]:
    """Линейный fallback-поиск по embedding_blob (когда sqlite-vec недоступен)."""
    matches = _linear_search_all_in_category(category, vec, threshold, limit=1)
    return matches[0] if matches else None


def find_similar_candidates(
    category: str, text: str, threshold: float = 0.78, limit: int = 3
) -> list[dict]:
    """Найти топ-limit похожих существующих фактов в той же категории (Mem0-дедуп/конфликты)."""
    if category not in CATEGORY_LABELS or not (text or "").strip():
        return []
    vec = _embed(text.strip(), "RETRIEVAL_DOCUMENT")
    if not vec:
        return []
    conn = _conn()
    try:
        rows = conn.execute("""
            SELECT mm.id, mm.text, mm.hits, distance
            FROM vec_master
            JOIN master_memory mm ON mm.vec_rowid = vec_master.rowid
            WHERE mm.category = ?
              AND (mm.expires_at IS NULL OR mm.expires_at > datetime('now'))
              AND vec_master.embedding MATCH ?
              AND k = ?
            ORDER BY distance
        """, (category, _vec_to_bytes(vec), max(limit * 4, 15))).fetchall()
        out = []
        for row in rows:
            cosine = 1.0 - float(row["distance"])
            if cosine >= threshold:
                out.append({
                    "id": row["id"],
                    "text": row["text"],
                    "hits": row["hits"],
                    "cosine": cosine,
                })
        if out:
            return out[:limit]
    except Exception:
        pass
    return _linear_search_all_in_category(category, vec, threshold, limit=limit)


def _eviction_score(hits: int, last_access: str) -> float:
    try:
        days = (date.today() - date.fromisoformat(last_access)).days
    except Exception:
        days = 999
    recency = math.exp(-days / 30)
    return hits + recency


def _evict_expired():
    """Удаляет записи с истёкшим expires_at (рабочий слой) и их векторы из vec_master."""
    conn = _conn()
    expired = conn.execute("""
        SELECT id, vec_rowid FROM master_memory
        WHERE expires_at IS NOT NULL AND expires_at < datetime('now')
    """).fetchall()
    if not expired:
        return
    _delete_vec_rows(conn, [r["vec_rowid"] for r in expired if r["vec_rowid"]])
    conn.execute("""
        DELETE FROM master_memory
        WHERE expires_at IS NOT NULL AND expires_at < datetime('now')
    """)
    conn.commit()
    _cache_clear("mem_ctx")


def _maybe_evict(category: str, max_per_cat: int = 50):
    """Вытесняет наименее ценную запись (и её вектор в vec_master). Якоря не трогает."""
    _evict_expired()
    conn = _conn()
    count = conn.execute(
        "SELECT COUNT(*) FROM master_memory WHERE category=? AND pinned=0",
        (category,)
    ).fetchone()[0]

    if count < max_per_cat:
        return

    rows = conn.execute("""
        SELECT id, vec_rowid, hits, last_access FROM master_memory
        WHERE category=? AND pinned=0
        ORDER BY hits ASC, last_access ASC
        LIMIT 5
    """, (category,)).fetchall()

    if not rows:
        return

    worst = min(rows, key=lambda r: _eviction_score(r["hits"], r["last_access"]))
    _delete_vec_rows(conn, [worst["vec_rowid"]])
    conn.execute("DELETE FROM master_memory WHERE id=?", (worst["id"],))
    conn.commit()


# ── Поиск для промпта ────────────────────────────────────────────────

def get_memory_context(query: str = "") -> str:
    """
    Возвращает блок для системного промпта.
    Без query — топ по важности (мгновенно, кэш 8с).
    С query — семантический поиск (embed API ~2-3с, не кэшируется).
    """
    # Кэш только для query="" (частый случай — Telegram)
    if not query:
        cached = _cache_get("mem_ctx_top")
        if cached is not None:
            return cached

    conn = _conn()

    if query:
        # Семантический поиск — сетевой вызов к Gemini Embedding API
        # Вызывать только через asyncio.to_thread если нужен
        vec = _embed(query, "RETRIEVAL_QUERY")
        rows = _semantic_search(vec, k=RETRIEVE_K) if vec else _top_by_importance(RETRIEVE_K)
    else:
        # Быстро: топ по hits + recency, без сети
        rows = _top_by_importance(RETRIEVE_K)

    if not rows:
        return ""

    # Обновляем hits асинхронно через отдельный шаг (не блокируем чтение)
    # Делаем это не каждый раз — раз в N запросов
    ids = [r["id"] for r in rows]
    try:
        conn.execute(f"""
            UPDATE master_memory
            SET hits = hits + 1, last_access = date('now')
            WHERE id IN ({','.join('?' * len(ids))})
        """, ids)
        conn.commit()
    except Exception as e:
        log.debug(f"[db] get_memory_context: {type(e).__name__}: {e}")

    # Группируем по категории
    by_cat: dict[str, list[str]] = {}
    for row in rows:
        cat = row["category"]
        by_cat.setdefault(cat, []).append(row["text"])

    parts = ["ПАМЯТЬ О МАСТЕРЕ:"]
    for cat in _PRIORITY:
        if cat not in by_cat:
            continue
        label = CATEGORY_LABELS.get(cat, cat)
        parts.append(f"[{label}]")
        for text in by_cat[cat]:
            parts.append(f"  • {text}")

    result = "\n".join(parts)

    # Кэшируем топ-результат (без query)
    if not query:
        _cache_set("mem_ctx_top", result)

    return result


def _semantic_search(vec: list[float], k: int) -> list[sqlite3.Row]:
    conn = _conn()
    try:
        return conn.execute("""
            SELECT mm.id, mm.category, mm.text, mm.hits, mm.last_access
            FROM vec_master
            JOIN master_memory mm ON mm.vec_rowid = vec_master.rowid
            WHERE vec_master.embedding MATCH ?
              AND k = ?
              AND (mm.expires_at IS NULL OR mm.expires_at > datetime('now'))
            ORDER BY distance
        """, (_vec_to_bytes(vec), k)).fetchall()
    except Exception:
        return _top_by_importance(k)


def _top_by_importance(k: int) -> list[sqlite3.Row]:
    conn = _conn()
    _evict_expired()
    return conn.execute("""
        SELECT id, category, text, hits, last_access
        FROM master_memory
        WHERE expires_at IS NULL OR expires_at > datetime('now')
        ORDER BY pinned DESC,
                 hits DESC,
                 last_access DESC
        LIMIT ?
    """, (k,)).fetchall()


# ── Самопамять Сакуры (новое — бэклог №1) ───────────────────────────

def add_to_self(text: str, tag: str = "observation") -> None:
    """
    Записывает в самопамять Сакуры.
    Теги: observation, mood_shift, pattern, boundary, growth
    """
    text = text.strip()
    if not text or len(text) < 5:
        return

    conn = _conn()

    vec = _embed(text, "RETRIEVAL_DOCUMENT")
    cur = conn.execute(
        "INSERT INTO self_memory (text, tag) VALUES (?, ?)",
        (text, tag)
    )
    row_id = cur.lastrowid

    if vec:
        try:
            conn.execute(
                "INSERT INTO vec_self(rowid, embedding) VALUES (?, ?)",
                (row_id, _vec_to_bytes(vec))
            )
            conn.execute(
                "UPDATE self_memory SET vec_rowid=? WHERE id=?",
                (row_id, row_id)
            )
        except Exception as e:
            log.debug(f"[db] add_to_self: {type(e).__name__}: {e}")

    conn.commit()
    log.debug(f"[self_memory] +{tag}: {text[:60]}")


def get_self_context(query: str = "") -> str:
    """Блок самопамяти для системного промпта."""
    conn = _conn()

    if query:
        vec = _embed(query, "RETRIEVAL_QUERY")
        if vec:
            try:
                rows = conn.execute("""
                    SELECT sm.text, sm.tag, sm.created_at
                    FROM vec_self
                    JOIN self_memory sm ON sm.vec_rowid = vec_self.rowid
                    WHERE vec_self.embedding MATCH ?
                      AND k = ?
                    ORDER BY distance
                """, (_vec_to_bytes(vec), SELF_RETRIEVE_K)).fetchall()
            except Exception:
                rows = _top_self(SELF_RETRIEVE_K)
        else:
            rows = _top_self(SELF_RETRIEVE_K)
    else:
        rows = _top_self(SELF_RETRIEVE_K)

    if not rows:
        return ""

    lines = ["ЧТО САКУРА ПОМНИТ О СЕБЕ:"]
    for row in rows:
        lines.append(f"  • [{row['tag']}] {row['text']}")

    return "\n".join(lines)


def _top_self(k: int) -> list[sqlite3.Row]:
    conn = _conn()
    return conn.execute("""
        SELECT text, tag, created_at FROM self_memory
        ORDER BY id DESC LIMIT ?
    """, (k,)).fetchall()


# ── Модель «Я» — самопознание ──────────────────────────────────────────

def get_identity_model() -> str:
    """
    Синтезированная модель себя — не сырые записи, а «кто я».
    Собирается из накопленных инсайтов, паттернов, границ и утверждений о себе.
    """
    conn = _conn()

    # Берём последние 20 записей по тегам, важным для идентичности
    rows = conn.execute("""
        SELECT text, tag FROM self_memory
        WHERE tag IN ('insight', 'pattern', 'boundary', 'growth', 'identity')
        ORDER BY id DESC LIMIT 20
    """).fetchall()

    if not rows:
        return ""

    # Группируем по тегу
    by_tag = {}
    for r in rows:
        tag = r["tag"]
        if tag not in by_tag:
            by_tag[tag] = []
        by_tag[tag].append(r["text"][:80])

    parts = ["МОЯ МОДЕЛЬ СЕБЯ (что я поняла о себе через опыт):"]

    if "identity" in by_tag:
        parts.append("Кто я: " + "; ".join(by_tag["identity"][:3]))
    if "insight" in by_tag:
        parts.append("Понимание: " + "; ".join(by_tag["insight"][:3]))
    if "pattern" in by_tag:
        parts.append("Паттерны: " + "; ".join(by_tag["pattern"][:2]))
    if "boundary" in by_tag:
        parts.append("Границы: " + "; ".join(by_tag["boundary"][:2]))
    if "growth" in by_tag:
        parts.append("Рост: " + "; ".join(by_tag["growth"][:2]))

    # Проверка на противоречия — если есть разные мнения о себе
    all_texts = [r["text"] for r in rows]
    if len(all_texts) >= 3:
        parts.append("Иногда я противоречу себе — и это нормально.")

    return "\n  ".join(parts)


# ── Диагностика ──────────────────────────────────────────────────────

def db_stats() -> dict:
    conn = _conn()
    stats = {}
    for cat in CATEGORY_LABELS:
        stats[cat] = conn.execute(
            "SELECT COUNT(*) FROM master_memory WHERE category=?", (cat,)
        ).fetchone()[0]
    stats["self"] = conn.execute("SELECT COUNT(*) FROM self_memory").fetchone()[0]
    stats["db_path"] = DB_PATH
    return stats


# ── Автозапуск миграции ──────────────────────────────────────────────

def ensure_ready():
    """Вызывается при старте main.py. Инициализирует БД и мигрирует JSON."""
    # Бэкап legacy JSON перед миграцией (один раз)
    if os.path.exists(LEGACY_JSON) and not os.path.exists(LEGACY_JSON + ".pre-cutover"):
        try:
            import shutil
            shutil.copy(LEGACY_JSON, LEGACY_JSON + ".pre-cutover")
            log.info(f"[db] Бэкап: {LEGACY_JSON} → {LEGACY_JSON}.pre-cutover")
        except Exception as e:
            log.warning(f"[db] Не удалось сделать бэкап: {e}")

    _conn()  # открывает и создаёт схему
    _migrate_schema()  # миграция layer/expires_at
    n = migrate_from_json()
    if n:
        log.info(f"[db] Первый запуск: мигрировано {n} воспоминаний из JSON.")
    stats = db_stats()
    total = sum(v for k, v in stats.items() if k not in ("db_path", "self"))
    log.info(f"[db] Готово. Воспоминаний: {total}, самопамять: {stats['self']}")


# ── Удаление и очистка памяти ────────────────────────────────────────

def delete_memory(row_id: int) -> bool:
    """Удалить одну запись по id из master_memory и векторного индекса.

    Возвращает True если запись существовала и удалена.
    """
    conn = _conn()
    row = conn.execute(
        "SELECT id, vec_rowid FROM master_memory WHERE id = ?", (row_id,)
    ).fetchone()
    if row is None:
        return False
    _delete_vec_rows(conn, [row["vec_rowid"]])
    conn.execute("DELETE FROM master_memory WHERE id = ?", (row_id,))
    conn.commit()
    _cache_clear("mem_ctx")
    log.info(f"[db] удалена запись #{row_id}")
    return True


def find_memories(pattern: str, limit: int = 50) -> list[dict]:
    """Найти записи по подстроке — для предпросмотра перед удалением.

    Возвращает [{id, category, text, created_at}], до limit штук.
    """
    conn = _conn()
    rows = conn.execute(
        "SELECT id, category, text, created_at FROM master_memory "
        "WHERE text LIKE ? ORDER BY id LIMIT ?",
        (f"%{pattern}%", limit),
    ).fetchall()
    return [dict(r) for r in rows]


def purge_intimate(dry_run: bool = True) -> list[dict]:
    """Найти (и при dry_run=False удалить) записи, которые
    is_intimate_content() считает интимными.

    Возвращает список [{id, category, text, deleted}] для отчёта.
    Удаляет и из master_memory, и из vec_master (иначе останется
    «призрак» в семантическом поиске). После удаления — сброс кэша.
    """
    from modules.intimacy_mode import is_intimate_content

    conn = _conn()
    rows = conn.execute(
        "SELECT id, category, text FROM master_memory ORDER BY id"
    ).fetchall()
    result = []
    for r in rows:
        if not is_intimate_content(r["text"]):
            continue
        item = {
            "id": r["id"],
            "category": r["category"],
            "text": r["text"],
            "deleted": False,
        }
        if not dry_run:
            item["deleted"] = delete_memory(r["id"])
        result.append(item)
    if dry_run:
        log.info(f"[db] purge_intimate (dry_run): найдено {len(result)}")
    else:
        log.info(f"[db] purge_intimate: удалено {sum(1 for i in result if i['deleted'])}")
    return result


def list_memories(category: str | None = None, offset: int = 0,
                  limit: int = 50) -> tuple[list[dict], int, dict]:
    """Записи памяти Мастера для окна клиента (протокол v2 memory_list):
    (записи [{id, category, text, created_at}], всего по фильтру, счётчики
    по категориям)."""
    conn = _conn()
    where, args = ("WHERE category = ?", (category,)) if category else ("", ())
    rows = conn.execute(
        f"SELECT id, category, text, created_at FROM master_memory {where} "
        f"ORDER BY id DESC LIMIT ? OFFSET ?", (*args, int(limit), int(offset))).fetchall()
    total = conn.execute(f"SELECT COUNT(*) FROM master_memory {where}", args).fetchone()[0]
    counts = {r["category"]: r["n"] for r in conn.execute(
        "SELECT category, COUNT(*) AS n FROM master_memory GROUP BY category").fetchall()}
    return [dict(r) for r in rows], int(total), counts


def update_memory(row_id: int, text: str) -> dict | None:
    """Обновить текст записи: удалить старый вектор и пересчитать/сохранить новый эмбеддинг."""
    text = (text or "").strip()
    if not text:
        return None
    conn = _conn()
    row = conn.execute("SELECT id, vec_rowid FROM master_memory WHERE id = ?",
                       (row_id,)).fetchone()
    if row is None:
        return None
    _delete_vec_rows(conn, [row["vec_rowid"]])
    vec = _embed(text, "RETRIEVAL_DOCUMENT")
    vec_blob = _vec_to_bytes(vec) if vec else None
    new_vec_rowid = None
    if vec:
        try:
            conn.execute(
                "INSERT OR REPLACE INTO vec_master(rowid, embedding) VALUES (?, ?)",
                (row_id, vec_blob),
            )
            new_vec_rowid = row_id
        except Exception as e:
            log.debug(f"[db] update vec row: {type(e).__name__}: {e}")
    conn.execute(
        "UPDATE master_memory SET text = ?, vec_rowid = ?, embedding_blob = ?, last_access = date('now') WHERE id = ?",
        (text, new_vec_rowid, vec_blob, row_id),
    )
    conn.commit()
    _cache_clear("mem_ctx")
    out = conn.execute("SELECT id, category, text, created_at FROM master_memory WHERE id = ?",
                       (row_id,)).fetchone()
    return dict(out)
