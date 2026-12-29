"""sakura_kernel/runtime.py — Единая воронка обработки хода и защищённый агентный цикл Tier 2.

Сводит все поверхности (Telegram текст/голос, ПК голос/текст, Samsung Galaxy A34, часы) в одну
строгую цепочку:
  TurnEnvelope -> Meta (/why, revoke) -> Tier 0 Reflex (Kill-Switch <2 мс)
               -> Layer 0.5 (TurnCoalescer + Negation Guard) -> Tier 1 PragmaticCompiler
               -> TaskStore (CAS version + monotonic constraints) -> PolicyGate
               -> Builtin Handler / Tier-2 Universal Agent Loop -> EpisodicLearningEngine.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from sakura_kernel.compiler import PragmaticCompiler
from sakura_kernel.learning import EpisodicLearningEngine
from sakura_kernel.policy_gate import (
    CapabilityGrant,
    GateDecision,
    PolicyGate,
    PolicyViolationError,
    StaleTaskVersionError,
)
from sakura_kernel.reflex import ReflexLayer, SpokenGraceWindow, TurnCoalescer
from sakura_kernel.state import (
    Illocution,
    Provenance,
    TaskState,
    TaskStatus,
    TaskStore,
)

log = logging.getLogger("sakura.kernel.runtime")

BuiltinExecutorFn = Callable[[TaskState, CapabilityGrant, bool], Awaitable[tuple[str, Any]]]
# Tier2StepModelFn: (state, projected_tools, history) -> {"type": "tool_call", "name": ..., "args": ..., "ui_context": ...} | {"type": "final", "reply": ...}
Tier2StepModelFn = Callable[[TaskState, list[dict[str, Any]], list[dict[str, Any]]], Awaitable[dict[str, Any]]]
Tier2ToolRunnerFn = Callable[[str, dict[str, Any], CapabilityGrant], Awaitable[Any]]


@dataclass(frozen=True)
class TurnEnvelope:
    text: str
    source_channel: str               # "telegram" | "voice:laptop" | "voice:pc" | "voice:phone"
    device_id: str = "laptop"
    is_voice: bool = False
    asr_min_conf: Optional[float] = None
    situation: dict[str, Any] = field(default_factory=dict)
    situation_fp: str = ""
    is_private: bool = False
    is_forwarded: bool = False


@dataclass(frozen=True)
class KernelOutcome:
    handled: bool                     # False -> чистый разговор, можно передать в обычный генератор ответа
    verdict: str                      # "executed" | "draft_staged" | "confirm" | "clarify" | "aborted" | "vent_blocked" | "non_directive" | "deferred" | "chat" | "meta"
    reply_text: Optional[str] = None
    task_state: Optional[TaskState] = None
    gate_decision: Optional[GateDecision] = None
    result_payload: Any = None
    abort_frames: tuple[dict[str, Any], ...] = ()
    advisory_chat_only: bool = False
    diagnostic_hint: str = ""


class CognitiveKernel:
    """Главный оркестратор когнитивного ядра Сакуры v4."""

    def __init__(
        self,
        *,
        db_path: str = "memory/sakura_kernel.db",
        store: Optional[TaskStore] = None,
        learning: Optional[EpisodicLearningEngine] = None,
        compiler: Optional[PragmaticCompiler] = None,
        trusted_call_checker: Optional[Callable[[str], bool]] = None,
        builtin_executor: Optional[BuiltinExecutorFn] = None,
        grace_s: float = 1.5,
        max_tier2_steps: int = 8,
    ):
        self.store = store or TaskStore(db_path=db_path)
        self.learning = learning or EpisodicLearningEngine(db_path=db_path)
        self.compiler = compiler or PragmaticCompiler()
        self.grace = SpokenGraceWindow(default_grace_s=grace_s)
        self.coalescer = TurnCoalescer(window_s=1.8)
        self._abort_outbox: list[dict[str, Any]] = []
        self.gate = PolicyGate(
            self.store,
            trusted_call_checker=trusted_call_checker,
            on_abort_frame=self._abort_outbox.append,
        )
        self.reflex = ReflexLayer(
            self.store,
            grace_window=self.grace,
            on_abort_broadcast=lambda st: self.gate.build_abort_frame(st),
        )
        self._builtin_exec = builtin_executor
        self._max_tier2_steps = max_tier2_steps

    def drain_abort_frames(self) -> tuple[dict[str, Any], ...]:
        frames = tuple(self._abort_outbox)
        self._abort_outbox.clear()
        return frames

    async def handle_turn(
        self,
        env: TurnEnvelope,
        *,
        tier2_tools: Optional[list[dict[str, Any]]] = None,
        tier2_model: Optional[Tier2StepModelFn] = None,
        tier2_runner: Optional[Tier2ToolRunnerFn] = None,
    ) -> KernelOutcome:
        raw_text = (env.text or "").strip()
        if not raw_text:
            return KernelOutcome(handled=False, verdict="chat")

        # Приватный режим и пересланные чужие сообщения никогда не мутируют обучение и не запускают внешние действия
        if env.is_forwarded:
            return KernelOutcome(handled=False, verdict="non_directive", advisory_chat_only=True)

        # 1. Прозрачность самообучения: /why и мгновенный откат правила
        if not env.is_private:
            if self.learning.is_why_question(raw_text):
                return KernelOutcome(
                    handled=True,
                    verdict="meta",
                    reply_text=self.learning.explain_why(env.source_channel),
                )
            if self.learning.is_revoke_command(raw_text):
                return KernelOutcome(
                    handled=True,
                    verdict="meta",
                    reply_text=self.learning.revoke_last_rule(env.source_channel),
                )

        # 2. Tier 0: Спинномозговой рефлекс (< 2 мс Kill-Switch «отбой/стоп» и 0-арг медиа)
        hit = self.reflex.match(raw_text, source_channel=env.source_channel)
        if hit is not None:
            if hit.kind == "abort":
                if not env.is_private:
                    self.learning.observe_implicit_feedback(env.source_channel, "undo")
                frames = self.drain_abort_frames()
                last_aborted = hit.aborted_tasks[0] if hit.aborted_tasks else None
                return KernelOutcome(
                    handled=True,
                    verdict="aborted",
                    reply_text="Хорошо, отбой. Всё остановила.",
                    task_state=last_aborted,
                    abort_frames=frames,
                )
            if hit.kind == "media" and hit.action_id:
                prov = Provenance(
                    turn_id=f"trn_{uuid.uuid4().hex[:10]}",
                    source_channel=env.source_channel,
                    utterance_span=raw_text,
                    asr_min_conf=env.asr_min_conf,
                )
                from sakura_kernel.state import Commitment, Illocution, IntentPatch
                patch = IntentPatch(
                    illocution=Illocution.DIRECTIVE,
                    commitment=Commitment.COMMITTED,
                    route="builtin",
                    action_id=hit.action_id,
                    target_device="pc",
                    goal_summary=f"Рефлекс {hit.action_id}",
                )
                st = self.store.apply(env.source_channel, patch, prov, raw_text)
                dec = self.gate.evaluate(st, is_voice=env.is_voice)
                return await self._execute_allowed(env, st, dec, draft_only=False)

        # 3. Слой 0.5: отслеживание догоняющих голосовых поправок после паузы VAD
        eff_text, is_fast_repair = self.coalescer.observe(env.source_channel, raw_text)
        active_before = self.store.latest_for_source(env.source_channel)
        if is_fast_repair and active_before is not None:
            # Мгновенно тормозим открытое окно голосового коммита предыдущей версии!
            self.grace.cancel(active_before.task_id)

        # 4. Tier 1: Компиляция прагматики и применение дельты к каноническому TaskState
        patch = await self.compiler.compile(
            eff_text,
            active_task=active_before,
            situation=env.situation,
            is_voice=env.is_voice,
            asr_min_conf=env.asr_min_conf,
        )
        prov = Provenance(
            turn_id=f"trn_{uuid.uuid4().hex[:10]}",
            source_channel=env.source_channel,
            utterance_span=eff_text[:200],
            asr_min_conf=env.asr_min_conf,
        )
        state = self.store.apply(env.source_channel, patch, prov, eff_text)

        # Если версия активной задачи выросла или задача отменена — отзываем старые исполнения на устройствах!
        if active_before is not None and active_before.task_id == state.task_id and state.version > active_before.version:
            self.grace.cancel(state.task_id)
            self.gate.build_abort_frame(state)

        # 5. Policy Gate: детерминированная проверка матрицы Прагматика × Радиус поражения + Запреты
        decision = self.gate.evaluate(state, is_voice=env.is_voice)
        frames = self.drain_abort_frames()

        if decision.verdict == "aborted":
            if not env.is_private:
                self.learning.observe_implicit_feedback(env.source_channel, "undo")
            return KernelOutcome(
                handled=True,
                verdict="aborted",
                reply_text="Хорошо, отменила.",
                task_state=state,
                gate_decision=decision,
                abort_frames=frames,
            )

        if decision.verdict == "block_vent":
            # Эмоциональный спуск пара: НОЛЬ внешних действий, НОЛЬ тупых вопросов «Удалить? Да/Нет»!
            diag = (
                "Владелец раздражён или использует гиперболу/сарказм. "
                "Внешние/деструктивные действия аппаратно заблокированы Policy Gate. "
                "Не переспрашивай подтверждение удаления/отправки — поддержи по-человечески или предложи R0-диагностику проблемы."
            )
            return KernelOutcome(
                handled=False,
                verdict="vent_blocked",
                task_state=state,
                gate_decision=decision,
                abort_frames=frames,
                advisory_chat_only=True,
                diagnostic_hint=diag,
            )

        if decision.verdict == "block_non_directive":
            return KernelOutcome(
                handled=False,
                verdict="non_directive",
                task_state=state,
                gate_decision=decision,
                abort_frames=frames,
                advisory_chat_only=True,
            )

        if decision.verdict == "clarify":
            state = self.store.transition_status(state.task_id, state.version, TaskStatus.CLARIFYING) or state
            return KernelOutcome(
                handled=True,
                verdict="clarify",
                reply_text=decision.user_prompt,
                task_state=state,
                gate_decision=decision,
                abort_frames=frames,
            )

        if decision.verdict == "require_confirm":
            state = self.store.transition_status(state.task_id, state.version, TaskStatus.AWAITING_CONFIRM) or state
            return KernelOutcome(
                handled=True,
                verdict="confirm",
                reply_text=decision.user_prompt,
                task_state=state,
                gate_decision=decision,
                abort_frames=frames,
            )

        if decision.verdict == "blocked_by_constraint":
            return KernelOutcome(
                handled=True,
                verdict="blocked_by_constraint",
                reply_text=decision.user_prompt or decision.reason,
                task_state=state,
                gate_decision=decision,
                abort_frames=frames,
            )

        if decision.verdict == "deferred_queued":
            return KernelOutcome(
                handled=True,
                verdict="deferred",
                reply_text=f"Запомнила. Выполню, когда сработает условие ({state.defer.target if state.defer else ''}).",
                task_state=state,
                gate_decision=decision,
                abort_frames=frames,
            )

        if state.route == "none":
            return KernelOutcome(
                handled=False,
                verdict="chat",
                task_state=state,
                gate_decision=decision,
                abort_frames=frames,
            )

        # 6. Исполнение (только черновик R0/R1 либо полное исполнение под надзором CapabilityGrant)
        draft_only = decision.verdict == "stage_draft_only"
        if state.route == "agent_tier2" and tier2_model is not None and tier2_runner is not None:
            return await self._execute_tier2(
                env,
                state,
                decision,
                tools=tier2_tools or [],
                step_model=tier2_model,
                tool_runner=tier2_runner,
                draft_only=draft_only,
                prior_abort_frames=frames,
            )

        return await self._execute_allowed(
            env,
            state,
            decision,
            draft_only=draft_only,
            prior_abort_frames=frames,
        )

    async def _execute_allowed(
        self,
        env: TurnEnvelope,
        state: TaskState,
        decision: GateDecision,
        *,
        draft_only: bool,
        prior_abort_frames: tuple[dict[str, Any], ...] = (),
    ) -> KernelOutcome:
        grant = decision.grant or self.gate.mint_grant(state)
        expected_v = state.version

        # В голосовом канале для R2/R3 держим SpokenGraceWindow (1.5 с barge-in окно для «...ой нет, отбой!»)
        if decision.verdict == "allow_with_grace" and env.is_voice:
            committed = await self.grace.wait_commit(
                self.store,
                state.task_id,
                expected_v,
                env.source_channel,
            )
            if not committed:
                latest = self.store.get(state.task_id)
                return KernelOutcome(
                    handled=True,
                    verdict="aborted",
                    reply_text="Отменила до выполнения.",
                    task_state=latest,
                    abort_frames=(*prior_abort_frames, *self.drain_abort_frames()),
                )

        exec_state = self.store.transition_status(state.task_id, expected_v, TaskStatus.EXECUTING)
        if exec_state is None:
            return KernelOutcome(
                handled=True,
                verdict="aborted",
                reply_text="Задача изменилась или была отменена до запуска.",
                task_state=self.store.get(state.task_id),
                abort_frames=(*prior_abort_frames, *self.drain_abort_frames()),
            )

        # Финальная CAS + Policy проверка непосредственно перед внешним вызовом!
        check_action = "tg_save_draft" if (draft_only and state.action_id in ("send_contact_message", "tg_send_message")) else (state.action_id or "search")
        try:
            self.gate.authorize_step(grant, check_action, exec_state.clean_params())
        except (PolicyViolationError, StaleTaskVersionError) as err:
            return KernelOutcome(
                handled=True,
                verdict="blocked_by_constraint",
                reply_text=str(err),
                task_state=self.store.get(state.task_id),
                gate_decision=decision,
                abort_frames=prior_abort_frames,
            )

        reply_text = "Черновик подготовлен (отправка не выполнялась)." if draft_only else "Готово."
        payload: Any = {"action_id": check_action, "params": exec_state.clean_params(), "draft_only": draft_only}
        if self._builtin_exec is not None:
            reply_text, payload = await self._builtin_exec(exec_state, grant, draft_only)

        next_st = TaskStatus.DRAFTING if draft_only else TaskStatus.COMPLETED
        done_state = self.store.transition_status(exec_state.task_id, expected_v, next_st) or exec_state

        if not env.is_private and not env.is_forwarded:
            goal_key = f"{check_action}:{exec_state.goal_summary[:40]}"
            self.learning.record_episode(
                source_channel=env.source_channel,
                situation_fp=env.situation_fp,
                goal_key=goal_key,
                utterance=env.text,
                action_id=check_action,
                trajectory=[{"tool": check_action, "summary": str(exec_state.clean_params())[:100]}],
                applied_rule_ids=done_state.applied_rule_ids,
            )

        return KernelOutcome(
            handled=True,
            verdict="draft_staged" if draft_only else "executed",
            reply_text=reply_text,
            task_state=done_state,
            gate_decision=decision,
            result_payload=payload,
            abort_frames=prior_abort_frames,
        )

    async def _execute_tier2(
        self,
        env: TurnEnvelope,
        state: TaskState,
        decision: GateDecision,
        *,
        tools: list[dict[str, Any]],
        step_model: Tier2StepModelFn,
        tool_runner: Tier2ToolRunnerFn,
        draft_only: bool,
        prior_abort_frames: tuple[dict[str, Any], ...] = (),
    ) -> KernelOutcome:
        """Защищённый цикл универсального агента Tier 2 с проекцией тулов и инспекцией каждого шага."""
        grant = decision.grant or self.gate.mint_grant(state)
        expected_v = state.version
        exec_state = self.store.transition_status(state.task_id, expected_v, TaskStatus.EXECUTING)
        if exec_state is None:
            return KernelOutcome(
                handled=True,
                verdict="aborted",
                reply_text="Задача была отменена до старта агента.",
                task_state=self.store.get(state.task_id),
                abort_frames=prior_abort_frames,
            )

        # Линия обороны 1: вырезаем запрещённые инструменты из видимости модели Tier 2
        projected_tools = self.gate.project_tools(tools, grant)
        trajectory: list[dict[str, Any]] = []
        final_reply = ""

        for _ in range(self._max_tier2_steps):
            step = await step_model(exec_state, projected_tools, trajectory)
            kind = str(step.get("type") or "final")
            if kind == "final":
                final_reply = str(step.get("reply") or "Задача выполнена.")
                break

            tool_name = str(step.get("name") or "").strip()
            tool_args = dict(step.get("args") or {})
            ui_ctx = dict(step.get("ui_context") or {})

            # Линия обороны 2 + 3: CAS-версия + глубокая инспекция аргументов (PowerShell / UIA / Telethon / Prompt Injection!)
            try:
                self.gate.authorize_step(grant, tool_name, tool_args, ui_context=ui_ctx)
            except StaleTaskVersionError:
                return KernelOutcome(
                    handled=True,
                    verdict="aborted",
                    reply_text="Остановила выполнение на лету: задача была изменена или отменена.",
                    task_state=self.store.get(state.task_id),
                    gate_decision=decision,
                    result_payload=trajectory,
                    abort_frames=(*prior_abort_frames, *self.drain_abort_frames()),
                )
            except PolicyViolationError as pve:
                log.warning("[kernel.tier2] шаг %s заблокирован Policy Gate: %s", tool_name, pve)
                trajectory.append({"tool": tool_name, "blocked": True, "error": str(pve)})
                # Возвращаем жёсткий отказ в историю агента, чтобы он завершил задачу в рамках разрешённого (например черновиком)
                continue

            res = await tool_runner(tool_name, tool_args, grant)
            trajectory.append({"tool": tool_name, "args": tool_args, "result": res, "summary": str(res)[:100]})
        else:
            final_reply = "Достигнут лимит шагов агента; промежуточный результат сохранён."

        next_st = TaskStatus.DRAFTING if draft_only else TaskStatus.COMPLETED
        done_state = self.store.transition_status(exec_state.task_id, expected_v, next_st) or exec_state
        if not env.is_private and not env.is_forwarded:
            self.learning.record_episode(
                source_channel=env.source_channel,
                situation_fp=env.situation_fp,
                goal_key=f"tier2:{exec_state.goal_summary[:40]}",
                utterance=env.text,
                action_id="agent_tier2",
                trajectory=trajectory,
                applied_rule_ids=done_state.applied_rule_ids,
            )

        return KernelOutcome(
            handled=True,
            verdict="draft_staged" if draft_only else "executed",
            reply_text=final_reply,
            task_state=done_state,
            gate_decision=decision,
            result_payload=trajectory,
            abort_frames=prior_abort_frames,
        )

    async def fire_deferred_trigger(self, trigger_kind: str, target: str) -> list[KernelOutcome]:
        """Запустить созревшие отложенные задачи (например after='pc') с повторной CAS и Policy проверкой!"""
        due = self.store.claim_due_deferred(trigger_kind, target)
        outcomes: list[KernelOutcome] = []
        for st in due:
            # Перепроверяем версию и запреты непосредственно перед запуском (защита от перезапуска и гонок!)
            if not st.is_defer_valid():
                continue
            dec = self.gate.evaluate(st, is_voice=False)
            if dec.verdict not in ("allow", "deferred_queued"):
                continue
            env = TurnEnvelope(
                text=st.goal_summary,
                source_channel=st.source_channel,
                device_id=st.target_device or target,
                is_voice=False,
            )
            out = await self._execute_allowed(env, st, dec, draft_only=False)
            outcomes.append(out)
        return outcomes
