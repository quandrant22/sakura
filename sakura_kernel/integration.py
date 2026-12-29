"""sakura_kernel/integration.py — Встраивание когнитивного ядра v4 в боевой тракт Сакуры.

Обеспечивает:
  1. Ранний прагматический щит для `adapters/telegram.py` и `adapters/ws.py` (перехват «отбой»
     внутри фразы, блокировка аффективного спуска пара без confirm-спама, защита от искажений
     частицы «не» в ASR, ответы `/why` и отзыв правил обучения, монотонная запись запретов).
  2. Сквозной объектный мандат `CapabilityGrant` в `contextvars` для цикла инструментов
     `_run_mind_tool` (`sakura_core/llm.py`) и GUI-агента `computer_use.py`.
"""

from __future__ import annotations

import contextvars
import json
import logging
import threading
from dataclasses import dataclass
from typing import Any, Optional

import config
from sakura_kernel.compiler import (
    _TRAILING_ABORT_RE,
    _VENT_HYPERBOLE_RE,
    extract_explicit_constraints,
)
from sakura_kernel.policy_gate import (
    CapabilityGrant,
    PolicyViolationError,
    StaleTaskVersionError,
)
from sakura_kernel.reflex import ABORT_REFLEXES, detect_asr_negation_anomaly, normalize_reflex_text
from sakura_kernel.runtime import CognitiveKernel
from sakura_kernel.state import (
    Affect,
    Commitment,
    Illocution,
    IntentPatch,
    Provenance,
)

log = logging.getLogger("sakura.kernel.integration")

_KERNEL_LOCK = threading.Lock()
_KERNEL: Optional[CognitiveKernel] = None
_ACTIVE_GRANT_VAR: contextvars.ContextVar[Optional[CapabilityGrant]] = contextvars.ContextVar(
    "sakura_active_grant", default=None
)


def is_enabled() -> bool:
    mode = str(getattr(config, "COGNITIVE_KERNEL", "v4") or "v4").strip().lower()
    return mode not in ("off", "0", "false", "v3", "legacy")


def get_kernel() -> CognitiveKernel:
    global _KERNEL
    with _KERNEL_LOCK:
        if _KERNEL is None:
            db_path = getattr(config, "KERNEL_DB_PATH", "memory/sakura_kernel.db")
            _KERNEL = CognitiveKernel(db_path=db_path)
        return _KERNEL


def reset_kernel(db_path: str = ":memory:") -> CognitiveKernel:
    """Сбросить синглтон ядра (для изолированных тестов)."""
    global _KERNEL
    with _KERNEL_LOCK:
        if _KERNEL is not None:
            try:
                _KERNEL.store.close()
                _KERNEL.learning.close()
            except Exception:
                pass
        _KERNEL = CognitiveKernel(db_path=db_path)
        return _KERNEL


def bind_grant(grant: Optional[CapabilityGrant]):
    return _ACTIVE_GRANT_VAR.set(grant)


def reset_grant(token) -> None:
    _ACTIVE_GRANT_VAR.reset(token)


@dataclass(frozen=True)
class IngressGuardResult:
    intercepted: bool = False         # True -> ответить reply_text и завершить ход немедленно
    reply_text: Optional[str] = None
    advisory_only: bool = False       # True -> запретить все роутеры команд, оставить только эмпатичный чат
    diagnostic_hint: str = ""
    grant: Optional[CapabilityGrant] = None
    abort_frames: tuple[dict[str, Any], ...] = ()


async def broadcast_abort_frames(frames: tuple[dict[str, Any], ...]) -> None:
    if not frames:
        return
    try:
        import modules.state as st
        for ws in list(st.connected_devices.values()):
            if ws is None:
                continue
            for frame in frames:
                try:
                    await ws.send(json.dumps(frame, ensure_ascii=False))
                except Exception:
                    pass
    except Exception as exc:
        log.debug("[kernel] broadcast_abort_frames skipped: %s", exc)


def _cancel_legacy_pendings(source_channel: str) -> None:
    """Синхронно погасить висящие черновики/ожидания старых подсистем при глобальном «отбой»."""
    try:
        from sakura_core import message_requests
        message_requests.clear_pending()
    except Exception:
        pass
    try:
        from sakura_core.bridge import get_router
        src = None if source_channel == "telegram" else source_channel
        get_router().session.cancel(source=src)
    except Exception:
        pass


def guard_incoming_turn(
    text: str,
    *,
    source_channel: str,
    is_voice: bool = False,
    is_private: bool = False,
    is_forwarded: bool = False,
    asr_min_conf: Optional[float] = None,
) -> IngressGuardResult:
    """Быстрый синхронный прагматический барьер на входе Telegram и WS."""
    if not is_enabled():
        return IngressGuardResult()
    raw = (text or "").strip()
    if not raw or is_forwarded:
        return IngressGuardResult()

    kernel = get_kernel()

    # 1. Прозрачность самообучения (/why и «Больше так не делай»)
    if not is_private:
        if kernel.learning.is_why_question(raw):
            return IngressGuardResult(
                intercepted=True,
                reply_text=kernel.learning.explain_why(source_channel),
            )
        if kernel.learning.is_revoke_command(raw):
            return IngressGuardResult(
                intercepted=True,
                reply_text=kernel.learning.revoke_last_rule(source_channel),
            )

    # 2. Отмена в конце составной фразы («Позвони маме отбой») — блокируем ДО любых регулярок!
    norm = normalize_reflex_text(raw)
    if _TRAILING_ABORT_RE.search(raw) and norm not in ABORT_REFLEXES:
        aborted = kernel.store.abort_active(None if source_channel == "telegram" else source_channel)
        for st_obj in aborted:
            kernel.grace.cancel(st_obj.task_id)
            kernel.gate.build_abort_frame(st_obj)
        _cancel_legacy_pendings(source_channel)
        if not is_private:
            kernel.learning.observe_implicit_feedback(source_channel, "undo")
        return IngressGuardResult(
            intercepted=True,
            reply_text="Хорошо, отбой.",
            abort_frames=kernel.drain_abort_frames(),
        )

    # 3. Акустическая аномалия отрицания в ASR («Васе мне отправляй», «только мне отправляй»)
    anom = detect_asr_negation_anomaly(raw, is_voice=is_voice, asr_min_conf=asr_min_conf)
    if anom.suspicious:
        return IngressGuardResult(
            intercepted=True,
            reply_text=(
                f"Расслышала «{anom.matched_span}» — уточни, пожалуйста: "
                "выполнить действие или НЕ выполнять?"
            ),
        )

    # 4. Эмоциональный спуск пара / мат-гипербола / сарказм («снеси нахуй весь этот проект»)
    if _VENT_HYPERBOLE_RE.search(raw):
        hint = (
            "ВНИМАНИЕ POLICY GATE: реплика Мастера — эмоциональный выплеск или гипербола/сарказм. "
            "Любые внешние, удаляющие или отправляющие действия аппаратно заблокированы. "
            "НЕ спрашивай «Удалить проект? Да/Нет» — поддержи по-человечески или предложи безопасную диагностику."
        )
        return IngressGuardResult(
            intercepted=False,
            advisory_only=True,
            diagnostic_hint=hint,
        )

    # 5. Извлечение и персистентная фиксация явных запретов («только не отправляй», «не трогай таблицу»)
    explicit_constraints, _ = extract_explicit_constraints(raw)
    active_task = kernel.store.latest_for_source(source_channel)
    if explicit_constraints and not is_private:
        prov = Provenance(
            turn_id="guard",
            source_channel=source_channel,
            utterance_span=raw[:200],
            asr_min_conf=asr_min_conf,
        )
        # Сохраняем запреты в сессионном скоупе канала, чтобы они пережили последующие реплики!
        scoped = tuple(
            type(c)(
                id=c.id,
                denied_effects=c.denied_effects,
                target_pattern=c.target_pattern,
                max_radius=c.max_radius,
                temporal_scope="session",
                label=c.label,
                provenance=prov,
                active=True,
            )
            for c in explicit_constraints
        )
        patch = IntentPatch(
            illocution=Illocution.DIRECTIVE,
            commitment=Commitment.COMMITTED,
            affect=Affect.CALM,
            route="agent_tier2",
            goal_summary=raw[:120],
            add_constraints=scoped,
            continues_active_task=active_task is not None,
        )
        active_task = kernel.store.apply(source_channel, patch, prov, raw)

    # Проверяем явное снятие запрета владельцем («ладно, теперь можешь отправлять»)
    elif active_task is not None and active_task.active_constraints():
        from sakura_kernel.state import _EXPLICIT_ALLOW_RE
        if _EXPLICIT_ALLOW_RE.search(raw):
            prov = Provenance(turn_id="revoke", source_channel=source_channel, utterance_span=raw[:200])
            cids = tuple(c.id for c in active_task.active_constraints())
            patch = IntentPatch(
                illocution=Illocution.DIRECTIVE,
                commitment=Commitment.COMMITTED,
                revoke_constraint_ids=cids,
                revoke_quote=raw,
                continues_active_task=True,
            )
            active_task = kernel.store.apply(source_channel, patch, prov, raw)

    if active_task is not None and active_task.active_constraints():
        grant = kernel.gate.mint_grant(active_task)
        return IngressGuardResult(grant=grant)

    return IngressGuardResult()


def check_mind_tool_allowed(
    tool_name: str,
    args: Optional[dict[str, Any]] = None,
    *,
    source_channel: Optional[str] = None,
) -> Optional[str]:
    """Проверить вызов инструмента внутри `_run_mind_tool` (`sakura_core/llm.py`).

    Возвращает текст отказа при нарушении запрета/версии, либо None, если вызов разрешён.
    """
    if not is_enabled():
        return None
    kernel = get_kernel()
    grant = _ACTIVE_GRANT_VAR.get()
    if grant is None and source_channel:
        st_obj = kernel.store.latest_for_source(source_channel)
        if st_obj is not None and st_obj.active_constraints():
            grant = kernel.gate.mint_grant(st_obj)
    if grant is None:
        return None
    try:
        kernel.gate.authorize_step(grant, tool_name, args or {})
        return None
    except (PolicyViolationError, StaleTaskVersionError) as err:
        log.warning("[kernel] _run_mind_tool(%s) заблокирован Policy Gate: %s", tool_name, err)
        return f"Заблокировано Policy Gate: {err}"


def check_computer_step_allowed(
    device_id: Optional[str],
    action: dict[str, Any],
    *,
    window_title: str = "",
) -> Optional[str]:
    """Проверить GUI-действие `computer_use.py` против активных запретов владельца."""
    if not is_enabled():
        return None
    kernel = get_kernel()
    grant = _ACTIVE_GRANT_VAR.get()
    if grant is None:
        for ch in (device_id or "", f"voice:{device_id}" if device_id else "", "telegram"):
            if not ch:
                continue
            st_obj = kernel.store.latest_for_source(ch)
            if st_obj is not None and st_obj.active_constraints():
                grant = kernel.gate.mint_grant(st_obj)
                break
    if grant is None:
        return None
    try:
        kernel.gate.inspect_ui_action(
            action,
            {"window_title": window_title},
            grant,
            grant.denied_effects,
        )
        return None
    except PolicyViolationError as err:
        log.warning("[kernel] computer_step заблокирован Policy Gate: %s", err)
        return str(err)
