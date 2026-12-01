"""Фоновые задачи памяти: батч-экстракция с Mem0-разрешением конфликтов, суммаризация, daily_analysis.

Перенесено из main.py (stage 7D).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from datetime import datetime

import config
from config import get_active_key, mark_key_used, MAIN_MODEL, BACKGROUND_MODEL_CHAIN  # noqa: F401 (compat for tests)
from memory.memory import (
    add_to_history, get_history, clear_history,
    needs_daily_analysis, mark_analysis_done,
    save_session_summary, clear_session_summary,
)
from modules.jsonio import save_json
from modules.threads import extract_threads
from memory.db import (
    add_to_category as db_add_to_category,
    delete_memory,
    find_similar_candidates,
    update_memory,
    write_gate_open,
)

log = logging.getLogger(__name__)

_REMEMBER_TRIGGER_RE = re.compile(r"\b(запомни|запиши|не\s+забудь)\b", re.IGNORECASE)
_TRIVIAL_TURN_RE = re.compile(
    r"^(привет\w*|хай|здравствуй\w*|здаров\w*|ку|доброе\s+утро|добрый\s+день|"
    r"добрый\s+вечер|спокойной\s+ночи|пока|ок|окей|ok|да|нет|ага|угу|"
    r"спасибо|спс|благодарю|понятно|ясно|хорошо|ладно|круто|класс|супер)[!.,?\s]*$",
    re.IGNORECASE,
)

_buffer_lock = threading.Lock()
_extract_buffer: list[tuple[str, str]] = []
_idle_flush_task: asyncio.Task | None = None


def _parse_json_dict(raw: str) -> dict | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def _extract_response_schema():
    from google.genai import types as _t
    str_arr = _t.Schema(type="ARRAY", items=_t.Schema(type="STRING"))
    return _t.Schema(
        type="OBJECT",
        required=[
            "facts", "interests", "preferences", "achievements",
            "patterns", "events", "notes", "entities", "relations",
        ],
        properties={
            "facts": str_arr,
            "interests": str_arr,
            "preferences": str_arr,
            "achievements": str_arr,
            "patterns": str_arr,
            "events": str_arr,
            "notes": str_arr,
            "entities": _t.Schema(
                type="ARRAY",
                items=_t.Schema(
                    type="OBJECT",
                    required=["name", "type"],
                    properties={
                        "name": _t.Schema(type="STRING"),
                        "type": _t.Schema(type="STRING"),
                        "date": _t.Schema(type="STRING", nullable=True),
                    },
                ),
            ),
            "relations": _t.Schema(
                type="ARRAY",
                items=_t.Schema(
                    type="OBJECT",
                    required=["from", "to", "rel"],
                    properties={
                        "from": _t.Schema(type="STRING"),
                        "to": _t.Schema(type="STRING"),
                        "rel": _t.Schema(type="STRING"),
                    },
                ),
            ),
        },
    )


def _mem0_decision_schema():
    from google.genai import types as _t
    return _t.Schema(
        type="OBJECT",
        required=["ops"],
        properties={
            "ops": _t.Schema(
                type="ARRAY",
                items=_t.Schema(
                    type="OBJECT",
                    required=["op"],
                    properties={
                        "op": _t.Schema(type="STRING", enum=["ADD", "UPDATE", "DELETE", "NOOP"]),
                        "target_id": _t.Schema(type="INTEGER", nullable=True),
                        "text": _t.Schema(type="STRING", nullable=True),
                    },
                ),
            ),
        },
    )


def _summarize_response_schema():
    from google.genai import types as _t
    return _t.Schema(
        type="OBJECT",
        required=["summary"],
        properties={"summary": _t.Schema(type="STRING")},
    )


def _daily_response_schema():
    from google.genai import types as _t
    str_arr = _t.Schema(type="ARRAY", items=_t.Schema(type="STRING"))
    return _t.Schema(
        type="OBJECT",
        required=["patterns", "preferences"],
        properties={
            "patterns": str_arr,
            "preferences": str_arr,
        },
    )


def _is_explicit_remember(text: str) -> bool:
    return bool(_REMEMBER_TRIGGER_RE.search(text or ""))


def _is_trivial_turn(user_message: str) -> bool:
    s = (user_message or "").strip()
    return not s or bool(_TRIVIAL_TURN_RE.match(s))


async def clean_slate():
    """Полный сброс памяти Сакуры."""
    clear_history()
    clear_session_summary()
    with _buffer_lock:
        _extract_buffer.clear()

    from memory.memory import MEMORY_FILE, _atomic_write
    empty = {
        "master":        {k: [] for k in ["facts","interests","preferences","achievements","patterns","events","notes"]},
        "last_updated":  str(datetime.now()),
        "last_analysis": None,
    }
    _atomic_write(MEMORY_FILE, empty)

    empty_rules = {
        "address":     None,
        "style":       [],
        "permissions": [],
        "behaviors":   [],
        "updated":     str(datetime.now()),
    }
    save_json("memory/rules.json", empty_rules)

    log.info("[Протокол] Чистый лист выполнен.")


def guarded_add(cat: str, item: str):
    """Обёртка для reflection_loop: два барьера."""
    from modules.intimacy_mode import consume_check, is_intimate_content
    if consume_check():
        log.info("[memory] reflection write skipped: intimacy in window")
        return False
    if is_intimate_content(item):
        log.info("[memory] интимный фильтр (reflection): cat=%s, %d симв.", cat, len(item))
        return False
    return db_add_to_category(cat, item)


async def _resolve_mem0_fact(cat: str, item: str, layer: str) -> str:
    """Mem0-разрешение конфликтов с существующей памятью: ADD | UPDATE(id) | DELETE(id) | NOOP."""
    from sakura_core.llm import generate as _llm_generate
    from google.genai import types
    from modules.memory_validator import get_contradiction_candidates

    candidates = await asyncio.to_thread(find_similar_candidates, cat, item, 0.78, 3)
    seen_ids = {c["id"] for c in candidates}
    for cand in await asyncio.to_thread(get_contradiction_candidates, item, cat, 3):
        if cand["id"] not in seen_ids:
            candidates.append(cand)
            seen_ids.add(cand["id"])
        if len(candidates) >= 3:
            break

    if not candidates:
        ok = await asyncio.to_thread(db_add_to_category, cat, item, layer)
        return f"ADD:{cat}" if ok is not False else ""

    existing_json = json.dumps(
        [{"id": c["id"], "text": c["text"]} for c in candidates[:3]],
        ensure_ascii=False,
    )
    prompt = (
        f"Категория: {cat}\n"
        f"Новый факт: {item}\n"
        f"Похожие существующие факты: {existing_json}\n\n"
        "Определи операции над памятью (Mem0):\n"
        "- NOOP — факт уже полностью отражён, менять ничего не нужно.\n"
        "- UPDATE — новый факт уточняет/исправляет существующий id (укажи target_id и обновлённый text).\n"
        "- DELETE — существующий факт id устарел или противоречит новому (укажи target_id; можно дополнить ADD нового).\n"
        "- ADD — новый независимый факт, добавить (укажи text).\n"
        'Верни JSON строго вида {"ops":[{"op":"ADD|UPDATE|DELETE|NOOP","target_id":null,"text":null}]}.'
    )
    try:
        schema = _mem0_decision_schema()
    except Exception:
        schema = None
    try:
        raw = await _llm_generate(
            [types.Content(role="user", parts=[types.Part(text=prompt)])],
            model=MAIN_MODEL,
            chain=BACKGROUND_MODEL_CHAIN,
            temperature=0.0,
            max_tokens=200,
            response_mime_type="application/json",
            response_schema=schema,
        )
        parsed = _parse_json_dict(raw)
    except Exception as e:
        log.debug(f"[memory] mem0 resolve fallback: {type(e).__name__}: {e}")
        parsed = None

    ops = (parsed or {}).get("ops") if isinstance(parsed, dict) else None
    if not isinstance(ops, list) or not ops:
        ok = await asyncio.to_thread(db_add_to_category, cat, item, layer)
        return f"ADD:{cat}" if ok is not False else ""

    actions_done: list[str] = []
    valid_ids = {c["id"] for c in candidates[:3]}
    for entry in ops:
        if not isinstance(entry, dict):
            continue
        op = str(entry.get("op") or "").strip().upper()
        target_id = entry.get("target_id")
        new_text = str(entry.get("text") or item).strip()
        if op == "NOOP":
            continue
        if op == "UPDATE" and isinstance(target_id, int) and target_id in valid_ids:
            res = await asyncio.to_thread(update_memory, target_id, new_text)
            if res:
                actions_done.append(f"UPDATE#{target_id}:{cat}")
        elif op == "DELETE" and isinstance(target_id, int) and target_id in valid_ids:
            if await asyncio.to_thread(delete_memory, target_id):
                actions_done.append(f"DELETE#{target_id}:{cat}")
        elif op == "ADD":
            ok = await asyncio.to_thread(db_add_to_category, cat, new_text, layer)
            if ok is not False:
                actions_done.append(f"ADD:{cat}")
    return ", ".join(actions_done)


async def _process_extract_batch(turns: list[tuple[str, str]]) -> None:
    if not turns:
        return
    if not write_gate_open():
        log.info("[memory] batch extraction skipped: write gate closed")
        return
    if not get_active_key():
        return
    try:
        from sakura_core.llm import generate as _llm_generate
        from google.genai import types
        from modules.intimacy_mode import is_intimate_content
        from modules.memory_validator import validate_fact

        dialogue_text = "\n---\n".join(
            f"Мастер: {u}\nСакура: {r}" for u, r in turns
        )
        prompt = (
            f"Фрагмент диалога ({len(turns)} реплик):\n{dialogue_text}\n\n"
            "Извлеки ТОЛЬКО то что Мастер явно сказал о себе. "
            "НЕ домысливай, НЕ делай выводов, НЕ интерпретируй. "
            "Только прямые факты из его слов. "
            "Игровой контекст (LEGO, Minecraft, GTA и т.д.) — это игра, не реальность. "
            "Команды ассистенту (следующий трек, пауза, открой и т.д.) — не записывать.\n"
            "Каждый факт помечай префиксом слоя:\n"
            "[L] — устойчивое: предпочтения, факты о Мастере, повторяющиеся паттерны, важные события жизни;\n"
            "[W] — временное: текущие задачи, состояния на этой неделе, незакрытые дела;\n"
            "Сиюминутное НЕ выводи вовсе: эмоции момента, обсуждения кода и архитектуры Sakura, "
            "разовые бытовые события, темы одного разговора.\n"
            'Верни JSON: {"facts":[],"interests":[],"preferences":[],'
            '"achievements":[],"patterns":[],"events":[],"notes":[],'
            '"entities":[{"name":"","type":"person|project|place|game|org|event|thing","date":""}],'
            '"relations":[{"from":"","to":"","rel":""}]}\n'
            "entities — люди/проекты/места/игры/события упомянутые в диалоге; "
            "date заполняй только для type=event в формате YYYY-MM-DD.\n"
            "relations — связи между ними.\n"
            "Если ничего нового — все массивы пустые. Максимум 3 пункта на массив."
        )
        try:
            schema = _extract_response_schema()
        except Exception:
            schema = None
        r = await _llm_generate(
            [types.Content(role="user", parts=[types.Part(text=prompt)])],
            model=MAIN_MODEL,
            chain=BACKGROUND_MODEL_CHAIN,
            response_mime_type="application/json",
            response_schema=schema,
        )
        if not r or not r.strip():
            log.warning("[memory] extraction skipped: LLM returned no response")
            return
        extracted = _parse_json_dict(r)
        if not extracted:
            return

        ents = extracted.pop("entities", []) or []
        rels = extracted.pop("relations", []) or []
        if ents or rels:
            try:
                from modules.graph import ingest as graph_ingest
                await asyncio.to_thread(graph_ingest, ents, rels)
            except Exception as _ge:
                log.debug(f"graph ingest: {_ge}")

        saved = []
        for cat, items in extracted.items():
            if not isinstance(items, list):
                continue
            for item in items:
                if not item or not isinstance(item, str):
                    continue
                layer = "long_term"
                if item.startswith("[L]"):
                    layer = "long_term"
                    item = item[3:].strip()
                elif item.startswith("[W]"):
                    layer = "working"
                    item = item[3:].strip()

                is_valid, reason = validate_fact(item, cat)
                if not is_valid:
                    log.debug(f"[memory] пропущено ({reason}): {item[:40]}")
                    continue
                if is_intimate_content(item):
                    log.info("[memory] интимный контент отфильтрован: cat=%s, %d симв.", cat, len(item))
                    continue
                res = await _resolve_mem0_fact(cat, item, layer)
                if res:
                    saved.append(f"{res}: {item[:40]}")
        if saved:
            log.info(f"[memory] батч({len(turns)}) обработан: {saved}")
        else:
            log.info(f"[memory] батч({len(turns)}): ничего нового не извлечено")

        for u, rep in turns:
            try:
                await asyncio.to_thread(extract_threads, u, rep)
            except Exception as _te:
                log.debug(f"threads: {_te}")

            try:
                from modules.capsules import should_create_sakura_capsule, create_sakura_capsule
                hint = should_create_sakura_capsule(u, rep)
                if hint:
                    await asyncio.to_thread(
                        create_sakura_capsule,
                        hint["observation"], hint["days"],
                        u[:80],
                    )
            except Exception as _ce:
                log.debug(f"sakura capsule: {_ce}")
    except Exception as e:
        log.error(f"Memory extraction error: {e}")


async def flush_memory_batch() -> None:
    """Принудительно сбросить накопленный батч экстракции памяти."""
    global _idle_flush_task
    with _buffer_lock:
        turns = list(_extract_buffer)
        _extract_buffer.clear()
        task = _idle_flush_task
        _idle_flush_task = None
    if task is not None and task is not asyncio.current_task() and not task.done():
        task.cancel()
    if turns:
        await _process_extract_batch(turns)


def _schedule_idle_flush() -> None:
    global _idle_flush_task
    idle_s = float(getattr(config, "MEMORY_EXTRACT_IDLE_S", 300.0) or 0.0)
    if idle_s <= 0:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _idle_flush_task is not None and not _idle_flush_task.done():
        _idle_flush_task.cancel()

    async def _wait_and_flush():
        try:
            await asyncio.sleep(idle_s)
            await flush_memory_batch()
        except asyncio.CancelledError:
            pass

    _idle_flush_task = loop.create_task(_wait_and_flush(), name="memory-batch-idle-flush")


async def extract_and_remember(user_message: str, reply: str, *, force: bool = False):
    """Буферизует содержательные реплики и запускает батч-экстракцию раз в N реплик или сразу по «запомни»."""
    from modules.intimacy_mode import is_active as _im_active, is_intimate_content
    if _im_active() or not write_gate_open() or is_intimate_content(user_message) or is_intimate_content(reply):
        log.info("[memory] extraction skipped: intimacy mode, write gate or content")
        return False

    explicit = _is_explicit_remember(user_message)
    if not force and not explicit and _is_trivial_turn(user_message):
        return False

    batch_size = max(1, int(getattr(config, "MEMORY_EXTRACT_BATCH_SIZE", 6) or 6))
    ready_turns: list[tuple[str, str]] | None = None
    with _buffer_lock:
        _extract_buffer.append((user_message, reply))
        if force or explicit or len(_extract_buffer) >= batch_size:
            ready_turns = list(_extract_buffer)
            _extract_buffer.clear()
            task = _idle_flush_task
            globals()["_idle_flush_task"] = None
            if task is not None and not task.done():
                task.cancel()
        else:
            _schedule_idle_flush()
            return False

    await _process_extract_batch(ready_turns)
    return True


async def summarize_session():
    from modules.intimacy_mode import is_active as _im_active
    if _im_active():
        log.info("[memory] summarize_session skipped: intimacy mode active")
        return
    history = await asyncio.to_thread(get_history)
    if len(history) < 10:
        return
    if not get_active_key():
        return
    try:
        from sakura_core.llm import generate as _llm_generate
        from google.genai import types

        hist_text = "\n".join([
            f"{'Мастер' if m['role'] == 'user' else 'Сакура'}: {m['parts'][0]}"
            for m in history[-40:]
        ])
        try:
            schema = _summarize_response_schema()
        except Exception:
            schema = None
        r = await _llm_generate(
            [types.Content(role="user", parts=[types.Part(
                text=f"Сделай краткое резюме диалога (макс 300 слов). Верни JSON {{\"summary\":\"...\"}}:\n{hist_text}"
            )])],
            model=MAIN_MODEL,
            chain=BACKGROUND_MODEL_CHAIN,
            response_mime_type="application/json",
            response_schema=schema,
        )
        parsed = _parse_json_dict(r)
        summary = (parsed.get("summary") if parsed else None) or (r or "").strip()
        if summary:
            await asyncio.to_thread(save_session_summary, summary)
            log.info("Резюме сессии обновлено")
    except Exception as e:
        log.error(f"Summarize error: {e}")


async def daily_analysis():
    while True:
        await asyncio.sleep(3600)
        from modules.intimacy_mode import is_active as _im_active_daily
        if _im_active_daily():
            log.info("[memory] daily analysis skipped: intimacy mode")
            continue
        if not await asyncio.to_thread(needs_daily_analysis):
            continue
        if not get_active_key():
            continue
        history = await asyncio.to_thread(get_history)
        if len(history) < 4:
            continue
        try:
            from sakura_core.llm import generate as _llm_generate
            from google.genai import types

            hist_text = "\n".join([f"{m['role']}: {m['parts'][0]}" for m in history[-40:]])
            try:
                schema = _daily_response_schema()
            except Exception:
                schema = None
            r = await _llm_generate(
                [types.Content(role="user", parts=[types.Part(
                    text=f"Выводы о паттернах поведения Мастера:\n{hist_text}\n"
                         'Верни JSON: {"patterns":[],"preferences":[]}'
                )])],
                model=MAIN_MODEL,
                chain=BACKGROUND_MODEL_CHAIN,
                response_mime_type="application/json",
                response_schema=schema,
            )
            data = _parse_json_dict(r) or {}
            for cat in ("patterns", "preferences"):
                for item in data.get(cat, []) or []:
                    if item and isinstance(item, str):
                        await asyncio.to_thread(db_add_to_category, cat, item)
            await asyncio.to_thread(mark_analysis_done)
            log.info(f"[memory] daily analysis: {sum(len(v) for v in data.values() if isinstance(v, list))} items")
        except Exception as e:
            log.error(f"Daily analysis error: {e}")
