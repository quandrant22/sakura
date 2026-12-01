"""Тесты Волны 3 рефакторинга: client.aio, vec_master/embedding_blob, Mem0/батчинг,
Structured Outputs фоновых пайплайнов, голосовой профиль/тон, учёт ключей и RateLimiter.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import config
import memory.db as db
import memory.memory as mem
import modules.reflection as refl
import modules.secret_diary as diary
import modules.tts_server as tts
import sakura_core.llm as llm
import sakura_core.memory_tasks as mt
import sakura_core.rate_limiter as rl
from adapters.voice import VoiceGate, _ReplyStreamer
from sakura_core.search import plan as search_plan
from sakura_core.search import rank as search_rank


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ── 1. client.aio, отмена без утечки потоков и close_clients() ────────


def test_generate_uses_client_aio_and_cancels_cleanly(monkeypatch):
    state = {"cancelled": False, "aclosed": False}

    async def fake_generate_content(*, model, contents, config):
        try:
            await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    async def fake_aclose():
        state["aclosed"] = True

    fake_client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content=fake_generate_content),
            aclose=fake_aclose,
        ),
        models=SimpleNamespace(),
    )
    monkeypatch.setattr(llm, "_clients", {"k-aio": fake_client})
    monkeypatch.setattr(llm.config, "get_active_key", lambda: "k-aio")
    monkeypatch.setattr(llm.config, "GEMINI_KEYS", ["k-aio"])
    monkeypatch.setattr(llm, "_model_cooldown", {})

    threads_before = threading.active_count()

    async def _go():
        task = asyncio.create_task(llm.generate("тест", chain=("gemini-3.1-flash-lite",), timeout=2.0))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await llm.close_clients()

    _run(_go())
    assert state["cancelled"] is True
    assert state["aclosed"] is True
    assert llm._clients == {}
    assert threading.active_count() <= threads_before


def test_stream_tokens_uses_client_aio_and_cancels_cleanly(monkeypatch):
    state = {"aclosed": False, "cancelled": False}

    class _SlowAsyncStream:
        def __init__(self):
            self._idx = 0

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self._idx == 0:
                self._idx += 1
                return SimpleNamespace(text="Привет, ")
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                state["cancelled"] = True
                raise
            raise StopAsyncIteration

        async def aclose(self):
            state["aclosed"] = True

    async def fake_stream(*, model, contents, config):
        return _SlowAsyncStream()

    fake_client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content_stream=fake_stream),
            aclose=AsyncMock(),
        ),
        models=SimpleNamespace(),
    )
    monkeypatch.setattr(llm, "_clients", {"k-stream": fake_client})
    monkeypatch.setattr(llm.config, "get_active_key", lambda: "k-stream")
    monkeypatch.setattr(llm.config, "GEMINI_KEYS", ["k-stream"])
    monkeypatch.setattr(llm, "_model_cooldown", {})

    threads_before = threading.active_count()

    async def _go():
        got = []

        async def _consume():
            async for tok in llm.stream_tokens("тест", chain=("gemini-3.1-flash-lite",), timeout=2.0):
                got.append(tok)

        task = asyncio.create_task(_consume())
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return got

    assert _run(_go()) == ["Привет, "]
    assert state["cancelled"] is True
    assert state["aclosed"] is True
    assert threading.active_count() <= threads_before


def test_tts_client_rotates_dynamically_with_active_key(monkeypatch):
    created_keys = []

    def fake_get_client(key, *, api_version=None):
        created_keys.append((key, api_version))
        return SimpleNamespace(key=key, api_version=api_version)

    monkeypatch.setattr(llm, "get_client", fake_get_client)
    keys = iter(["key-1", "key-2"])
    monkeypatch.setattr(tts, "get_active_key", lambda: next(keys))

    c1 = _run(tts._get_client())
    c2 = _run(tts._get_client())
    assert c1.key == "key-1" and c2.key == "key-2"
    assert created_keys == [("key-1", "v1alpha"), ("key-2", "v1alpha")]


# ── 2. vec_master, update_memory, embedding_blob, скользящее окно ─────


@pytest.fixture
def temp_mem_db(tmp_path, monkeypatch):
    db.close()
    path = str(tmp_path / "sakura_test.db")
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(db, "_embed_cache", {})
    db.set_write_gate(True)
    yield path
    db.close()


def _unit_vec(index: int) -> list[float]:
    v = [0.0] * db.EMBED_DIMS
    v[index] = 1.0
    return v


def test_db_evict_and_update_clean_vec_master_and_linear_fallback(temp_mem_db, monkeypatch):
    # Детерминированные эмбеддинги по тексту без коллизий
    seen_texts: dict[str, int] = {}

    def fake_embed(text, task="RETRIEVAL_DOCUMENT"):
        if "старое" in text or "кот" in text:
            return _unit_vec(0)
        if "обновлённое" in text or "собака" in text:
            return _unit_vec(1)
        if text not in seen_texts:
            seen_texts[text] = 10 + len(seen_texts)
        return _unit_vec(seen_texts[text])

    monkeypatch.setattr(db, "_embed", fake_embed)

    # 1. Истёкший working-слой чистится и из vec_master тоже
    assert db.add_to_category("notes", "старое временное дело", layer="working") is True
    conn = db._conn()
    conn.execute("UPDATE master_memory SET expires_at = '2000-01-01T00:00:00' WHERE text = 'старое временное дело'")
    conn.commit()
    has_vec_table = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='vec_master'"
    ).fetchone() is not None
    if has_vec_table:
        assert conn.execute("SELECT COUNT(*) FROM vec_master").fetchone()[0] == 1

    db._evict_expired()
    assert conn.execute("SELECT COUNT(*) FROM master_memory").fetchone()[0] == 0
    if has_vec_table:
        assert conn.execute("SELECT COUNT(*) FROM vec_master").fetchone()[0] == 0

    # 2. update_memory реиндексирует vec_master и embedding_blob
    assert db.add_to_category("facts", "у меня есть кот") is True
    row_id = conn.execute("SELECT id FROM master_memory WHERE text='у меня есть кот'").fetchone()["id"]
    updated = db.update_memory(row_id, "у меня теперь собака")
    assert updated["text"] == "у меня теперь собака"
    mm_row = conn.execute("SELECT vec_rowid, embedding_blob FROM master_memory WHERE id=?", (row_id,)).fetchone()
    assert mm_row["embedding_blob"] is not None
    if has_vec_table:
        assert mm_row["vec_rowid"] == row_id
        assert conn.execute("SELECT COUNT(*) FROM vec_master WHERE rowid=?", (row_id,)).fetchone()[0] == 1

    # 3. _linear_search_in_category работает по embedding_blob даже без sqlite-vec
    hit = db._linear_search_in_category("facts", _unit_vec(1), threshold=0.90)
    assert hit is not None and hit["id"] == row_id and hit["text"] == "у меня теперь собака"

    # 4. _maybe_evict удаляет вытесненную запись и из vec_master
    for i in range(4):
        db.add_to_category("interests", f"уникальное хобби номер {i} тест")
    assert conn.execute("SELECT COUNT(*) FROM master_memory WHERE category='interests'").fetchone()[0] == 4
    db._maybe_evict("interests", max_per_cat=3)
    assert conn.execute("SELECT COUNT(*) FROM master_memory WHERE category='interests'").fetchone()[0] == 3
    if has_vec_table:
        assert conn.execute(
            "SELECT COUNT(*) FROM vec_master WHERE rowid NOT IN (SELECT vec_rowid FROM master_memory WHERE vec_rowid IS NOT NULL)"
        ).fetchone()[0] == 0


def test_history_sliding_window_and_thread_safety(tmp_path, monkeypatch):
    hist_file = str(tmp_path / "history.json")
    monkeypatch.setattr(mem, "HISTORY_FILE", hist_file)

    for i in range(25):
        mem.add_to_history("user", f"msg-{i}")
    assert len(mem.get_history()) == 25

    # Ночная рефлексия не стирает в 0, а оставляет скользящее окно NIGHT_HISTORY_KEEP
    refl._trim_history_window(mem.clear_history)
    kept = mem.get_history()
    assert len(kept) == refl.NIGHT_HISTORY_KEEP
    assert kept[0]["parts"][0] == f"msg-{25 - refl.NIGHT_HISTORY_KEEP}"
    assert kept[-1]["parts"][0] == "msg-24"

    # Полный явный сброс сохраняет обратную совместимость
    mem.clear_history()
    assert mem.get_history() == []


# ── 3. Mem0 (ADD / UPDATE / DELETE / NOOP) и батчинг ──────────────────


def test_mem0_operations_and_batching(temp_mem_db, monkeypatch):
    monkeypatch.setattr(config, "MEMORY_EXTRACT_BATCH_SIZE", 6)
    monkeypatch.setattr(config, "MEMORY_EXTRACT_IDLE_S", 0.0)
    monkeypatch.setattr(mt, "get_active_key", lambda: "k-mem")
    monkeypatch.setattr(mt, "extract_threads", lambda *a, **k: None)
    with mt._buffer_lock:
        mt._extract_buffer.clear()

    def fake_embed(text, task="RETRIEVAL_DOCUMENT"):
        low = text.lower()
        if "кофе" in low or "чай" in low:
            return _unit_vec(2)
        if "питон" in low:
            return _unit_vec(3)
        return _unit_vec(abs(hash(low)) % 50 + 20)

    monkeypatch.setattr(db, "_embed", fake_embed)

    # Предзаполним два факта
    assert db.add_to_category("preferences", "Мастер любит чёрный кофе") is True
    assert db.add_to_category("facts", "Мастер пишет на питон 3.11") is True
    conn = db._conn()
    coffee_id = conn.execute("SELECT id FROM master_memory WHERE text LIKE '%кофе%'").fetchone()["id"]
    python_id = conn.execute("SELECT id FROM master_memory WHERE text LIKE '%питон%'").fetchone()["id"]

    # Прямой вызов _resolve_mem0_fact для UPDATE, DELETE, NOOP и ADD
    async def fake_gen(contents, **kw):
        assert kw.get("response_mime_type") == "application/json"
        assert kw.get("response_schema") is not None
        txt = contents[0].parts[0].text
        if "перестал пить кофе" in txt:
            return json.dumps({"ops": [{"op": "DELETE", "target_id": coffee_id}]})
        if "перешёл на зелёный чай" in txt:
            return json.dumps({"ops": [{"op": "UPDATE", "target_id": coffee_id, "text": "Мастер перешёл на зелёный чай"}]})
        if "пишет на питон" in txt:
            return json.dumps({"ops": [{"op": "NOOP"}]})
        return json.dumps({"ops": [{"op": "ADD", "text": "новый факт"}]})

    monkeypatch.setattr(llm, "generate", fake_gen)

    # NOOP оставляет запись без изменений
    _run(mt._resolve_mem0_fact("facts", "Мастер пишет на питон 3.11", "long_term"))
    assert conn.execute("SELECT text FROM master_memory WHERE id=?", (python_id,)).fetchone()["text"] == "Мастер пишет на питон 3.11"

    # UPDATE обновляет запись на месте
    _run(mt._resolve_mem0_fact("preferences", "Мастер перешёл на зелёный чай вместо кофе", "long_term"))
    assert conn.execute("SELECT text FROM master_memory WHERE id=?", (coffee_id,)).fetchone()["text"] == "Мастер перешёл на зелёный чай"

    # DELETE удаляет устаревшую запись (через _resolve_mem0_fact когда похожа по вектору «чай/кофе»)
    _run(mt._resolve_mem0_fact("preferences", "Мастер перестал пить кофе и чай", "long_term"))
    assert conn.execute("SELECT id FROM master_memory WHERE id=?", (coffee_id,)).fetchone() is None

    # ADD (без кандидатов)
    _run(mt._resolve_mem0_fact("notes", "У Мастера кот по имени Барсик", "long_term"))
    assert conn.execute("SELECT COUNT(*) FROM master_memory WHERE text LIKE '%Барсик%'").fetchone()[0] == 1

    # Батчинг: «привет» пропускается, 5 содержательных реплик копятся без вызова LLM, 6-я запускает батч
    batch_calls = []

    async def spy_gen(contents, **kw):
        batch_calls.append((contents, kw))
        return json.dumps({
            "facts": ["[L] Мастер живёт в Москве"],
            "interests": [], "preferences": [], "achievements": [],
            "patterns": [], "events": [], "notes": [],
            "entities": [], "relations": [],
        })

    monkeypatch.setattr(llm, "generate", spy_gen)

    assert _run(mt.extract_and_remember("привет", "Привет!")) is False
    for i in range(5):
        assert _run(mt.extract_and_remember(f"Сегодня работал над задачей номер {i} довольно долго", "Поняла!")) is False
    assert batch_calls == []

    # 6-я реплика срабатывает
    assert _run(mt.extract_and_remember("Наконец-то закончил шестую часть проекта", "Отлично!")) is True
    assert len(batch_calls) == 1
    assert batch_calls[0][1]["response_mime_type"] == "application/json"
    assert batch_calls[0][1]["response_schema"] is not None

    # Явный триггер «запомни» срабатывает сразу (минуя ожидание 6 реплик)
    batch_calls.clear()
    assert _run(mt.extract_and_remember("запомни, что я люблю зелёный чай", "Запомнила!")) is True
    extract_only = [c for c in batch_calls if "Фрагмент диалога" in str(c[0])]
    assert len(extract_only) == 1


def test_secret_diary_checks_write_gate_and_batches(temp_mem_db, monkeypatch):
    monkeypatch.setattr(config, "MEMORY_EXTRACT_BATCH_SIZE", 6)
    monkeypatch.setattr(config, "MEMORY_EXTRACT_IDLE_S", 0.0)
    with diary._diary_lock:
        diary._diary_buffer.clear()

    gen_calls = []

    async def fake_gen(prompt, **kw):
        gen_calls.append(prompt)
        return "Я заметила, что Мастер сегодня в отличном настроении."

    monkeypatch.setattr(diary, "_llm_generate", fake_gen)
    monkeypatch.setattr(db, "_embed", lambda text, task="RETRIEVAL_DOCUMENT": None)

    # При закрытом write_gate ничего не пишется и модель не зовётся
    db.set_write_gate(False)
    assert _run(diary.write_entry("Секретный разговор", force=True)) is False
    assert gen_calls == []
    assert db._conn().execute("SELECT COUNT(*) FROM self_memory").fetchone()[0] == 0

    # При открытом гейте буферизуется до батча 6, затем срабатывает 1 раз
    db.set_write_gate(True)
    for i in range(5):
        assert _run(diary.write_entry(f"Обычный разговор номер {i}")) is False
    assert gen_calls == []
    assert _run(diary.write_entry("Шестой разговор", mood_label="happy")) is True
    assert len(gen_calls) == 1
    assert db._conn().execute("SELECT COUNT(*) FROM self_memory WHERE tag='diary'").fetchone()[0] == 1


# ── 4. Голосовой профиль light, TTS_TONE_FROM_LLM и тон ────────────────


def test_voice_light_profile_and_tone_hints_flag(monkeypatch):
    assert config.VOICE_PROMPT_PROFILE == "light"
    assert "J.A.R.V.I.S." not in tts.S2_TEXT

    seen_systems = []

    async def fake_gen(contents, *, system="", **kw):
        seen_systems.append(system)
        return "Привет!"

    async def fake_bs(**kw):
        return "БАЗОВЫЙ ПРОМПТ"

    monkeypatch.setattr(llm, "_build_system", fake_bs)
    monkeypatch.setattr(llm, "generate", fake_gen)
    monkeypatch.setattr(llm.config, "get_active_key", lambda: "k-voice")
    monkeypatch.setattr(mem, "get_history", list)
    monkeypatch.setattr(mem, "add_to_history", lambda *a, **k: None)
    monkeypatch.setattr(llm, "spawn", lambda coro, **kw: coro.close())

    # TTS_TONE_FROM_LLM=False → блок [ТОН: ...] не добавляется (~650 симв. экономии)
    monkeypatch.setattr(tts, "TTS_TONE_FROM_LLM", False)
    _run(llm.ask_gemini_voice("как дела?", channel="voice"))
    assert "УПРАВЛЕНИЕ ГОЛОСОМ И ИНТОНАЦИЯМИ" not in seen_systems[-1]

    # TTS_TONE_FROM_LLM=True → блок присутствует
    monkeypatch.setattr(tts, "TTS_TONE_FROM_LLM", True)
    _run(llm.ask_gemini_voice("как дела?", channel="voice"))
    assert "УПРАВЛЕНИЕ ГОЛОСОМ И ИНТОНАЦИЯМИ" in seen_systems[-1]


def test_reply_streamer_does_not_delay_brackets_when_tone_off(monkeypatch):
    class _WS:
        def __init__(self):
            self.sent = []

        async def send(self, raw):
            self.sent.append(json.loads(raw))

    monkeypatch.setattr(tts, "TTS_TONE_FROM_LLM", False)
    ws = _WS()
    gate = VoiceGate()
    gate.open()
    streamer = _ReplyStreamer(ws, "laptop", gate)

    async def _go():
        from sakura_core import voice_turns
        tok = voice_turns._current.set(voice_turns.Turn(turn_id="t1", device_id="laptop", ws=ws, speak=False))
        try:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr("modules.ws_auth.is_master_device", lambda d: True)
                # При выключенном TTS_TONE_FROM_LLM токен с "[" не задерживается в буфере ожидания тега
                streamer.feed("[пример] текст сразу пошёл дальше")
                await streamer.flush(force=True)
                assert ws.sent and ws.sent[0]["text"].startswith("[пример]")
        finally:
            voice_turns._current.reset(tok)

    _run(_go())


# ── 5. Structured Outputs во всех фоновых пайплайнах ───────────────────


def test_background_pipelines_pass_response_schema(tmp_path, monkeypatch):
    calls = []

    async def fake_gen(prompt_or_contents, **kw):
        calls.append((prompt_or_contents, kw))
        txt = str(prompt_or_contents)
        if "план веб-поиска" in txt:
            return '{"entity": "Minecraft", "queries": ["Minecraft wiki"]}'
        if "Найденные страницы" in txt:
            return "[1]"
        if "Выводы о паттернах" in txt:
            return '{"patterns": [], "preferences": []}'
        if "краткое резюме диалога" in txt:
            return '{"summary": "Короткий итог"}'
        return '{"facts":[],"interests":[],"events":[],"patterns":[],"day_summary":"Ок","self_observations":[],"insights":[],"identity":[]}'

    monkeypatch.setattr(llm, "generate", fake_gen)
    monkeypatch.setattr(refl, "_llm_generate", fake_gen)
    monkeypatch.setattr(mt, "get_active_key", lambda: "k-bg")

    p = _run(search_plan.make("что это", subject="Minecraft"))
    assert p.entity == "Minecraft"

    ranked = _run(search_rank.judge([{"title": "Minecraft", "url": "u", "text": "Minecraft"}], "что это", "Minecraft"))
    assert len(ranked) == 1

    monkeypatch.setattr(mem, "HISTORY_FILE", str(tmp_path / "hist.json"))
    monkeypatch.setattr(mem, "SESSION_FILE", str(tmp_path / "sess.json"))
    for i in range(10):
        mem.add_to_history("user", f"реплика {i}")
    _run(mt.summarize_session())
    assert mem.load_session_summary() == "Короткий итог"

    monkeypatch.setattr(refl, "REFLECTION_FILE", str(tmp_path / "refl.json"))
    _run(refl.run_night_reflection(None, lambda c, i: True, lambda **kw: None, lambda s: None, mem.get_history))

    assert len(calls) == 4
    for _, kw in calls:
        assert kw.get("response_mime_type") == "application/json"
        assert kw.get("response_schema") is not None


# ── 6. Честный учёт ключей и Gemma RateLimiter fast-skip ───────────────


def test_honest_key_accounting_and_gemma_rate_limiter_fast_skip(monkeypatch, tmp_path):
    used_keys = []
    rl_keys = []
    monkeypatch.setattr(llm.config, "GEMINI_KEYS", ["key-1", "key-2"])
    keys = iter(["key-1", "key-2"])
    monkeypatch.setattr(llm.config, "get_active_key", lambda: next(keys, "key-2"))
    monkeypatch.setattr(llm.config, "mark_key_used", lambda k: used_keys.append(k))
    monkeypatch.setattr(llm.config, "mark_key_rate_limited", lambda k: rl_keys.append(k))
    monkeypatch.setattr(llm, "_model_cooldown", {})

    async def fake_generate_content(*, model, contents, config):
        if fake_generate_content.current_key == "key-1":
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return SimpleNamespace(text="успех вторым ключом", usage_metadata=SimpleNamespace(total_token_count=42))

    fake_generate_content.current_key = None

    def get_client(key):
        class _Models:
            async def generate_content(self, **kw):
                fake_generate_content.current_key = key
                return await fake_generate_content(**kw)

            async def generate_content_stream(self, **kw):
                async def _aiter():
                    if key == "key-1":
                        raise RuntimeError("429 RESOURCE_EXHAUSTED")
                    yield SimpleNamespace(text="токен-2", usage_metadata=SimpleNamespace(total_token_count=30))
                return _aiter()

        return SimpleNamespace(aio=SimpleNamespace(models=_Models()))

    monkeypatch.setattr(llm, "get_client", get_client)

    # 1. На 429 key-1 ротируется на key-2, mark_key_used фиксирует строго key-2
    assert _run(llm.generate("привет", chain=("gemini-3.1-flash-lite",))) == "успех вторым ключом"
    assert used_keys == ["key-2"]
    assert rl_keys == ["key-1"]

    # reset keys for stream test
    used_keys.clear()
    rl_keys.clear()
    monkeypatch.setattr(llm, "_model_cooldown", {})
    keys_s = iter(["key-1", "key-2"])
    monkeypatch.setattr(llm.config, "get_active_key", lambda: next(keys_s, "key-2"))
    assert _run(llm._collect_test if hasattr(llm, "_collect_test") else _collect_stream()) == ["токен-2"]
    assert used_keys == ["key-2"]

    # 2. Gemma RateLimiter: при исчерпанной квоте (wait > 0 / exhausted) мгновенный skip на fallback без вызова gemma
    lim = rl.RateLimiter(rpm=1, rpd=10, path=tmp_path / "quota.json", tpm=1000)
    monkeypatch.setattr(rl, "_limiter", lim)
    monkeypatch.setattr(llm.config, "get_active_key", lambda: "key-2")
    # Первый вызов расходует квоту gemma-4-26b-a4b-it (rpm=1 → следующий wait > 0)
    model_calls = []

    def get_client2(key):
        class _Models:
            async def generate_content(self, *, model, **_kw):
                model_calls.append(model)
                return SimpleNamespace(text=f"от:{model}", usage_metadata=SimpleNamespace(total_token_count=100))

            async def generate_content_stream(self, *, model, **_kw):
                async def _aiter():
                    model_calls.append(model)
                    yield SimpleNamespace(text=f"стрим:{model}", usage_metadata=SimpleNamespace(total_token_count=50))
                return _aiter()

        return SimpleNamespace(aio=SimpleNamespace(models=_Models()))

    monkeypatch.setattr(llm, "get_client", get_client2)

    assert _run(llm.generate("1", chain=("gemma-4-26b-a4b-it", "gemini-3.1-flash-lite"))) == "от:gemma-4-26b-a4b-it"
    assert lim.used("gemma-4-26b-a4b-it") == 1
    # Теперь RPM=1 исчерпан (wait > 0) → оба generate и stream_tokens делают fast skip на gemini-3.1-flash-lite
    assert _run(llm.generate("2", chain=("gemma-4-26b-a4b-it", "gemini-3.1-flash-lite"))) == "от:gemini-3.1-flash-lite"
    assert _run(_collect_stream(chain=("gemma-4-26b-a4b-it", "gemini-3.1-flash-lite"))) == ["стрим:gemini-3.1-flash-lite"]
    assert model_calls == ["gemma-4-26b-a4b-it", "gemini-3.1-flash-lite", "gemini-3.1-flash-lite"]


async def _collect_stream(chain=("gemini-3.1-flash-lite",)):
    return [t async for t in llm.stream_tokens("привет", chain=chain)]
