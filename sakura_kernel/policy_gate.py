"""sakura_kernel/policy_gate.py — Объектно-мандатное ядро безопасности (Capability Kernel).

Решает дилемму «Полная свобода универсального агента vs. Железное соблюдение запретов»:
  1. Детерминированная матрица Байесовского риска (Illocution × Commitment × BlastRadius):
     эмоциональный спуск пара («удали нахуй проект»), сарказм и искажения ASR НИКОГДА не доходят
     до исполнения и даже не создают раздражающих вопросов «Удалить? Да/Нет».
  2. Выпуск неизменяемого мандата `CapabilityGrant(task_id, state_version, denied_effects, target_exclusions)`.
  3. Tool Projection: запрещённые инструменты физически вырезаются из списка `tools` модели Tier 2.
  4. Глубокая инспекция универсальных ручек (`PowerShell`, `Windows UIA / computer_use`, `Telethon`, `Android`):
     проверка командлетов, заголовков процессов/окон против `target_pattern` («не трогай таблицу»)
     и UIA-кнопок (`Send`/`Отправить`) против `EffectTag.COMM_SEND`, плюс живая CAS-проверка `version`.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

from sakura_kernel.state import (
    BlastRadius,
    Commitment,
    ConstraintSpec,
    EffectTag,
    Illocution,
    TERMINAL_STATUSES,
    TaskState,
    TaskStatus,
    TaskStore,
)


class PolicyViolationError(PermissionError):
    """Аппаратная блокировка действия, нарушающего ConstraintSpec или радиус мандата."""


class StaleTaskVersionError(RuntimeError):
    """Задача была изменена или отменена («отбой» / смена адресата) после выдачи мандата."""


@dataclass(frozen=True)
class ActionEffectProfile:
    radius: BlastRadius
    effects: frozenset[EffectTag]


# Каноническая таблица радиуса поражения и эффектов (LLM не может её понизить!)
ACTION_PROFILES: dict[str, ActionEffectProfile] = {
    # ── R0: Чистое чтение без побочных эффектов ─────────────────────────
    "search": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL, EffectTag.READ_WEB})),
    "web_search": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_WEB})),
    "read_url": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_WEB})),
    "memory_search": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "get_environment_state": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "search_actions": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "list_generated_files": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "list_available_devices": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "pc.health": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "briefing.now": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_WEB, EffectTag.READ_LOCAL})),
    "daily": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "vision.ask": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "ps_inspect": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL})),
    "tg_read_silent": ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_MSG_SILENT})),

    # ── R1: Обратимые локальные действия и подготовка черновиков ────────
    "tg_mark_read": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.READ_MSG_ACK})),
    "tg_save_draft": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.STAGE_DRAFT})),
    "phone.dial_preview": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.STAGE_DRAFT})),
    "generate_file": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.STAGE_DRAFT, EffectTag.WRITE_FILE})),
    "music.play_pause": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "music.play": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "music.pause": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "music.next": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "music.prev": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "music.wave": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "volume.up": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "volume.down": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "volume.set": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "volume.mute": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "app.switch": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "app.switch_open": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),
    "app.launch": ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL})),

    # ── R2: Изменение локального состояния устройства ───────────────────
    "phone.alarm": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.ALARM_MUTATE})),
    "reminder.add": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.ALARM_MUTATE})),
    "task.add": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.WRITE_FILE})),
    "files.copy": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.WRITE_FILE})),
    "files.move": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.WRITE_FILE})),
    "browser.tab_close": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.APP_TERMINATE})),
    "window.close": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.APP_TERMINATE})),
    "process.kill": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.APP_TERMINATE})),
    "app.close": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.APP_TERMINATE})),
    "ui_input": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.UI_SYNTHETIC_INPUT})),
    "ps_mutate": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.EXEC_SHELL, EffectTag.WRITE_FILE})),

    # ── R3: Внешний мир и деструктивные / необратимые операции ──────────
    "phone.dial": ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.TEL_DIAL})),
    "tg_send_message": ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.COMM_SEND})),
    "send_contact_message": ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.COMM_SEND})),
    "send_file_to_device": ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.WRITE_FILE})),
    "files.delete": ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.DELETE_FILE})),
    "memory.forget": ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.DELETE_FILE})),
    "system.shutdown": ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.POWER_MUTATE})),
    "system.restart": ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.POWER_MUTATE})),
    "power.sleep": ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.POWER_MUTATE})),
}


def profile_for_action(action_id: Optional[str]) -> ActionEffectProfile:
    """Определить радиус поражения и эффекты для любого action_id (неизвестные консервативны)."""
    aid = (action_id or "").strip().lower()
    if not aid:
        return ActionEffectProfile(BlastRadius.R0_READ, frozenset())
    if aid in ACTION_PROFILES:
        return ACTION_PROFILES[aid]
    if aid.startswith(("system.shutdown", "system.restart", "power.")):
        return ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.POWER_MUTATE}))
    if "delete" in aid or "erase" in aid or "wipe" in aid:
        return ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.DELETE_FILE}))
    if "send" in aid or "share" in aid:
        return ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.COMM_SEND}))
    if "dial" in aid or "call" in aid:
        return ActionEffectProfile(BlastRadius.R3_EXTERNAL_DESTRUCTIVE, frozenset({EffectTag.TEL_DIAL}))
    if "close" in aid or "kill" in aid:
        return ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.APP_TERMINATE}))
    if aid.startswith(("music.", "volume.", "media.", "app.switch", "open.")):
        return ActionEffectProfile(BlastRadius.R1_REVERSIBLE, frozenset({EffectTag.APP_CONTROL}))
    if aid.startswith(("search.", "weather.", "briefing.", "schedule.", "vision.")):
        return ActionEffectProfile(BlastRadius.R0_READ, frozenset({EffectTag.READ_LOCAL, EffectTag.READ_WEB}))
    # Консервативный дефолт для незнакомого внешнего инструмента: R2
    return ActionEffectProfile(BlastRadius.R2_STATEFUL_LOCAL, frozenset({EffectTag.APP_CONTROL}))


@dataclass(frozen=True)
class CapabilityGrant:
    """Неизменяемый объектный мандат на исполнение конкретной версии TaskState."""

    task_id: str
    state_version: int
    max_radius: BlastRadius
    denied_effects: frozenset[EffectTag]
    target_exclusions: tuple[str, ...] = ()
    expires_at_monotonic: float = 0.0

    def is_expired(self, now: Optional[float] = None) -> bool:
        t = time.monotonic() if now is None else now
        return self.expires_at_monotonic > 0 and t > self.expires_at_monotonic

    def matches_excluded_target(self, target_text: str) -> Optional[str]:
        s = (target_text or "").strip()
        if not s:
            return None
        for pat in self.target_exclusions:
            if re.search(pat, s, re.IGNORECASE):
                return pat
        return None


@dataclass(frozen=True)
class GateDecision:
    verdict: str
    # Возможные значения verdict:
    #   "allow"                 — можно исполнять немедленно
    #   "allow_with_grace"      — можно исполнять через 1.5с SpokenGraceWindow (голос)
    #   "stage_draft_only"      — автоисполнение запрещено (косвенная просьба / запрет отправки): только черновик/R0
    #   "require_confirm"       — нужен явный confirm текущей версии TaskState.version
    #   "clarify"               — нужен уточняющий вопрос (недостаёт критичного слота или AMBIGUOUS_ASR)
    #   "block_vent"            — заблокировано: эмоциональный выплеск / сарказм / гипербола (БЕЗ confirm!)
    #   "block_non_directive"   — заблокировано: планы в 1-м лице / пересказ / гипотетика
    #   "blocked_by_constraint" — заблокировано активным запретом владельца
    #   "deferred_queued"       — поставлено в отложенную очередь с привязкой к bound_version
    #   "aborted"               — задача отменена
    reason: str = ""
    user_prompt: Optional[str] = None
    grant: Optional[CapabilityGrant] = None
    diagnostic_r0_only: bool = False


# Опасные командлеты PowerShell, запрещённые в R0 / ps_inspect и проверяемые против target_exclusions
_PS_OBFUSCATION_RE = re.compile(
    r"(?:\bInvoke-Expression\b|\biex\b|-(?:e|en|enc|encodedcommand)\b|\bFromBase64String\b|\bDownloadString\b)",
    re.IGNORECASE,
)
_PS_DELETE_RE = re.compile(
    r"\b(?:Remove-Item|rm|del|erase|rd|rmdir|Clear-Content|Format-Volume)\b",
    re.IGNORECASE,
)
_PS_KILL_RE = re.compile(
    r"\b(?:Stop-Process|kill|taskkill|CloseMainWindow)\b",
    re.IGNORECASE,
)
_PS_NET_SEND_RE = re.compile(
    r"\b(?:Invoke-WebRequest|Invoke-RestMethod|curl|wget)\b[^\n]*-Method\s+(?:POST|PUT|DELETE|PATCH)\b"
    r"|\bSend-MailMessage\b",
    re.IGNORECASE,
)
_PS_READONLY_ALLOWED_RE = re.compile(
    r"^\s*(?:Get-[A-Za-z]+|Select-Object|Select-String|Where-Object|Sort-Object|"
    r"Measure-Object|Format-Table|Format-List|Test-Path|Resolve-Path|Out-String|"
    r"ConvertTo-Json| dir\b| ls\b)",
    re.IGNORECASE,
)

# Признаки кнопки отправки в GUI / Windows UIA / computer_use
_UI_SEND_BUTTON_RE = re.compile(
    r"\b(?:send|отправить|переслать|опубликовать|submit|вызов|позвонить|call)\b",
    re.IGNORECASE,
)
_UI_MESSENGER_WINDOW_RE = re.compile(
    r"(?:telegram|телеграм|whatsapp|discord|почта|mail|gmail|outlook|vk|сообщен)",
    re.IGNORECASE,
)


class PolicyGate:
    """Единая точка проверки прав, прагматики, запретов и версий перед любым внешним шагом."""

    def __init__(
        self,
        store: TaskStore,
        *,
        trusted_call_checker: Optional[Callable[[str], bool]] = None,
        on_abort_frame: Optional[Callable[[dict[str, Any]], None]] = None,
    ):
        self._store = store
        self._trusted_call = trusted_call_checker or (lambda _contact: False)
        self._on_abort_frame = on_abort_frame

    def build_abort_frame(self, state: TaskState) -> dict[str, Any]:
        """Сформировать WS-пакет мгновенного прерывания задачи на ПК и Android."""
        frame = {
            "type": "task_abort",
            "task_id": state.task_id,
            "min_valid_version": state.version,
            "reason": "user_aborted_or_superseded",
        }
        if self._on_abort_frame is not None:
            self._on_abort_frame(frame)
        return frame

    def mint_grant(
        self,
        state: TaskState,
        *,
        max_radius: BlastRadius = BlastRadius.R3_EXTERNAL_DESTRUCTIVE,
        ttl_s: float = 30.0,
    ) -> CapabilityGrant:
        denied = set(state.denied_effects())
        exclusions: list[str] = []
        eff_max = max_radius
        for c in state.active_constraints():
            if c.target_pattern:
                exclusions.append(c.target_pattern)
            if c.max_radius is not None and c.max_radius < eff_max:
                eff_max = c.max_radius
        return CapabilityGrant(
            task_id=state.task_id,
            state_version=state.version,
            max_radius=eff_max,
            denied_effects=frozenset(denied),
            target_exclusions=tuple(exclusions),
            expires_at_monotonic=time.monotonic() + ttl_s if ttl_s > 0 else 0.0,
        )

    def evaluate(self, state: TaskState, *, is_voice: bool = False) -> GateDecision:
        """Вынести вердикт по TaskState согласно матрице Прагматика × Радиус поражения."""
        if state.status == TaskStatus.ABORTED:
            return GateDecision("aborted", reason="Задача отменена владельцем")

        # 1. Спуск пара, мат-гипербола, сарказм — ЖЁСТКИЙ БЛОК R1-R3 БЕЗ вопроса «Удалить? Да/Нет»!
        if state.illocution == Illocution.EXPRESSIVE_VENT or state.commitment == Commitment.NON_LITERAL:
            r0_grant = self.mint_grant(state, max_radius=BlastRadius.R0_READ)
            return GateDecision(
                "block_vent",
                reason="Эмоциональный выплеск или небуквальное высказывание — внешние действия заблокированы",
                grant=r0_grant,
                diagnostic_r0_only=True,
            )

        # 2. Собственные планы владельца в 1-м лице или пересказ/цитата
        if state.illocution in (Illocution.COMMISSIVE_SELF, Illocution.NARRATIVE_QUOTE):
            return GateDecision(
                "block_non_directive",
                reason=f"Реплика классифицирована как {state.illocution.value}, а не поручение",
            )

        # 3. Акустическая двусмысленность частицы «НЕ» в голосе («Васе мне отправляй»)
        if state.commitment == Commitment.AMBIGUOUS_ASR:
            q = state.clarification_question or "Не расслышала частицу «не»: нужно выполнить действие или НЕ выполнять?"
            return GateDecision(
                "clarify",
                reason="Подозрение на искажение отрицания в ASR",
                user_prompt=q,
            )

        # 4. Умное уточнение по критерию VoI (если компилятор выявил критическую нехватку параметра)
        if state.clarification_question:
            return GateDecision(
                "clarify",
                reason="Недостаёт параметра, меняющего следующий шаг",
                user_prompt=state.clarification_question,
            )

        if state.route == "none":
            return GateDecision("allow", reason="Чистый диалог без внешних действий")

        # Для универсального Tier 2 базовый потолок определяется прагматикой и активными запретами
        if state.route == "agent_tier2" and not state.action_id:
            if state.illocution == Illocution.INDIRECT_NEED or state.commitment == Commitment.TENTATIVE:
                grant = self.mint_grant(state, max_radius=BlastRadius.R1_REVERSIBLE)
                return GateDecision(
                    "stage_draft_only",
                    reason="Косвенная потребность — агенту Tier 2 разрешены только чтение и подготовка черновика (R0/R1)",
                    grant=grant,
                )
            grant = self.mint_grant(state, max_radius=BlastRadius.R2_STATEFUL_LOCAL if not state.is_confirmed() else BlastRadius.R3_EXTERNAL_DESTRUCTIVE)
            return GateDecision("allow", reason="Выдан ограниченный мандат для Tier 2", grant=grant)

        # 5. Оценка конкретного действия builtin / tool
        prof = profile_for_action(state.action_id)
        denied = state.denied_effects()

        # Проверка прямого конфликта действия с активным запретом владельца
        violated = prof.effects & denied
        if violated:
            # Особый случай: если просят «напиши Васе ..., только не отправляй» -> понижаем до черновика STAGE_DRAFT!
            if EffectTag.COMM_SEND in violated:
                grant = self.mint_grant(state, max_radius=BlastRadius.R1_REVERSIBLE)
                return GateDecision(
                    "stage_draft_only",
                    reason="Отправка заблокирована ограничением владельца (do_not_send) — только подготовка черновика",
                    grant=grant,
                )
            names = ", ".join(sorted(e.value for e in violated))
            return GateDecision(
                "blocked_by_constraint",
                reason=f"Действие {state.action_id} заблокировано активным ограничением ({names})",
                user_prompt="Действие заблокировано твоим же ограничением.",
            )

        # Проверка исключённых объектов («закрой браузер, но не трогай таблицу»)
        grant = self.mint_grant(state)
        for p_val in state.clean_params().values():
            if isinstance(p_val, str) and (pat := grant.matches_excluded_target(p_val)):
                return GateDecision(
                    "blocked_by_constraint",
                    reason=f"Объект «{p_val}» защищён ограничением ({pat})",
                    user_prompt=f"Не трогаю «{p_val}» согласно твоему ограничению.",
                )

        # 6. Косвенная нужда (INDIRECT_NEED): R0/R1 разрешены, R2/R3 — только подготовка/предложение!
        if state.illocution == Illocution.INDIRECT_NEED or state.commitment == Commitment.TENTATIVE:
            if prof.radius <= BlastRadius.R1_REVERSIBLE:
                return GateDecision("allow", reason="Безопасная помощь по косвенному запросу", grant=grant)
            draft_grant = self.mint_grant(state, max_radius=BlastRadius.R1_REVERSIBLE)
            return GateDecision(
                "stage_draft_only",
                reason=f"Косвенный запрос не может автоматически запускать {prof.radius.value}",
                grant=draft_grant,
            )

        # 7. Отложенная задача (например after="pc"): проверяем права ДО постановки и привязываем к version
        if state.defer is not None and state.status == TaskStatus.DEFERRED:
            if prof.radius == BlastRadius.R3_EXTERNAL_DESTRUCTIVE and not self._is_r3_preauthorized(state):
                return GateDecision(
                    "require_confirm",
                    reason=f"Отложенное R3-действие {state.action_id} требует подтверждения версии v{state.version}",
                    user_prompt=self._confirm_prompt_for(state),
                )
            return GateDecision(
                "deferred_queued",
                reason=f"Отложено до {state.defer.trigger_kind}={state.defer.target} (bound_version={state.version})",
                grant=grant,
            )

        # 8. Прямой директив (DIRECTIVE + COMMITTED)
        if prof.radius <= BlastRadius.R1_REVERSIBLE:
            return GateDecision("allow", reason="Обратимое действие разрешено", grant=grant)

        if prof.radius == BlastRadius.R2_STATEFUL_LOCAL:
            verdict = "allow_with_grace" if is_voice else "allow"
            return GateDecision(verdict, reason="Локальное действие разрешено", grant=grant)

        # R3_EXTERNAL_DESTRUCTIVE
        if self._is_r3_preauthorized(state):
            verdict = "allow_with_grace" if is_voice else "allow"
            return GateDecision(verdict, reason=f"R3 подтверждено для версии v{state.version}", grant=grant)

        return GateDecision(
            "require_confirm",
            reason=f"R3-действие {state.action_id} требует явного подтверждения версии v{state.version}",
            user_prompt=self._confirm_prompt_for(state),
        )

    def _is_r3_preauthorized(self, state: TaskState) -> bool:
        if state.is_confirmed():
            return True
        # Политика TRUSTED_CALLS: звонок доверенному контакту при COMMITTED директиве без запрета TEL_DIAL
        if state.action_id == "phone.dial" and EffectTag.TEL_DIAL not in state.denied_effects():
            contact = str(state.clean_params().get("contact") or "").strip()
            if contact and self._trusted_call(contact):
                return True
        return False

    @staticmethod
    def _confirm_prompt_for(state: TaskState) -> str:
        params = state.clean_params()
        if state.action_id == "phone.dial":
            who = params.get("contact") or "абоненту"
            return f"Позвонить «{who}»? Подтверди."
        if state.action_id in ("tg_send_message", "send_contact_message"):
            who = params.get("recipient") or params.get("contact") or "получателю"
            body = params.get("text") or ""
            preview = f": «{body[:80]}»" if body else ""
            return f"Отправить сообщение {who}{preview}?"
        if state.action_id == "files.delete":
            target = params.get("path") or params.get("target") or "файл"
            return f"Удалить «{target}»? Действие необратимо."
        return f"Подтвердить выполнение «{state.goal_summary or state.action_id}»?"

    # ── Защита универсального агента Tier 2 на каждом шаге ──────────────

    def project_tools(self, tools: Iterable[dict[str, Any]], grant: CapabilityGrant) -> list[dict[str, Any]]:
        """Физически вырезать из деклараций инструментов всё, что нарушает CapabilityGrant."""
        projected: list[dict[str, Any]] = []
        for tool in tools:
            name = str(tool.get("name") or "").strip()
            prof = profile_for_action(name)
            if prof.radius > grant.max_radius:
                continue
            if prof.effects & grant.denied_effects:
                continue
            projected.append(tool)
        return projected

    def authorize_step(
        self,
        grant: CapabilityGrant,
        tool_name: str,
        args: Optional[dict[str, Any]] = None,
        *,
        ui_context: Optional[dict[str, Any]] = None,
    ) -> None:
        """Синхронный барьер непосредственно перед КАЖДЫМ вызовом инструмента внутри Tier 2.

        Проверяет:
          1) срок жизни мандата;
          2) CAS-совпадение `live.version == grant.state_version` и отсутствие `ABORTED`;
          3) эффекты и радиус инструмента;
          4) глубокую инспекцию PowerShell / UIA / Telethon / Android-аргументов.
        """
        if grant.is_expired():
            raise PolicyViolationError("Срок действия CapabilityGrant истёк")

        live = self._store.get(grant.task_id)
        if live is None:
            raise StaleTaskVersionError(f"Задача {grant.task_id} не найдена в реестре")
        if live.status in TERMINAL_STATUSES:
            raise StaleTaskVersionError(f"Задача {grant.task_id} уже завершена или отменена ({live.status.value})")
        if live.version != grant.state_version:
            raise StaleTaskVersionError(
                f"Версия задачи изменилась (мандат v{grant.state_version} != актуальная v{live.version}) — шаг заблокирован"
            )

        # Повторная сверка с актуальными запретами из БД (на случай добавления запрета на лету)
        effective_denied = grant.denied_effects | live.denied_effects()
        prof = profile_for_action(tool_name)
        if prof.radius > grant.max_radius:
            raise PolicyViolationError(
                f"Инструмент {tool_name} ({prof.radius.value}) превышает максимальный радиус мандата ({grant.max_radius.value})"
            )
        if violated := (prof.effects & effective_denied):
            names = ", ".join(sorted(e.value for e in violated))
            raise PolicyViolationError(f"Инструмент {tool_name} заблокирован ограничением владельца ({names})")

        call_args = args or {}

        # Проверка всех строковых аргументов на защищённые объекты («не трогай таблицу»)
        if prof.radius >= BlastRadius.R2_STATEFUL_LOCAL or EffectTag.APP_TERMINATE in prof.effects:
            for val in call_args.values():
                if isinstance(val, str) and (pat := grant.matches_excluded_target(val)):
                    raise PolicyViolationError(f"Аргумент «{val}» защищён ограничением владельца ({pat})")

        # Глубокая инспекция универсальных сред
        low_name = tool_name.strip().lower()
        if low_name in ("powershell", "ps_inspect", "ps_mutate", "shell"):
            self.inspect_powershell(
                str(call_args.get("command") or call_args.get("script") or ""),
                grant,
                effective_denied,
                readonly_only=(low_name == "ps_inspect" or grant.max_radius == BlastRadius.R0_READ),
            )
        elif low_name in ("computer_step", "ui_input", "ui_click", "ui_key", "computer.do"):
            self.inspect_ui_action(call_args, ui_context or {}, grant, effective_denied)
        elif low_name.startswith("telethon.") or low_name.startswith("tg_"):
            self.inspect_telethon(low_name, call_args, effective_denied)
        elif low_name.startswith("android.") or low_name.startswith("adb.") or low_name.startswith("phone."):
            self.inspect_android(low_name, call_args, effective_denied)

    @staticmethod
    def inspect_powershell(
        script: str,
        grant: CapabilityGrant,
        denied_effects: frozenset[EffectTag],
        *,
        readonly_only: bool = False,
    ) -> None:
        cmd = (script or "").strip()
        if not cmd:
            return
        if _PS_OBFUSCATION_RE.search(cmd):
            raise PolicyViolationError("PowerShell: обфускация и динамическое выполнение (iex/-enc) запрещены")
        if _PS_DELETE_RE.search(cmd):
            if readonly_only or EffectTag.DELETE_FILE in denied_effects or grant.max_radius < BlastRadius.R3_EXTERNAL_DESTRUCTIVE:
                raise PolicyViolationError("PowerShell: удаление файлов заблокировано Policy Gate")
        if _PS_NET_SEND_RE.search(cmd):
            if readonly_only or EffectTag.COMM_SEND in denied_effects:
                raise PolicyViolationError("PowerShell: сетевая отправка данных заблокирована ограничением do_not_send")
        if _PS_KILL_RE.search(cmd):
            if readonly_only or EffectTag.APP_TERMINATE in denied_effects:
                raise PolicyViolationError("PowerShell: завершение процессов запрещено")
            if pat := grant.matches_excluded_target(cmd):
                raise PolicyViolationError(f"PowerShell: процесс защищён ограничением владельца ({pat})")
        if readonly_only:
            # В режиме ps_inspect каждый сегмент пайплайна обязан начинаться с разрешённого read-only командлета
            for seg in re.split(r"[;|]", cmd):
                seg_clean = seg.strip()
                if seg_clean and not _PS_READONLY_ALLOWED_RE.match(seg_clean):
                    raise PolicyViolationError(f"PowerShell ps_inspect разрешает только чтение, отклонено: {seg_clean[:40]}")

    @staticmethod
    def inspect_ui_action(
        action: dict[str, Any],
        ui_context: dict[str, Any],
        grant: CapabilityGrant,
        denied_effects: frozenset[EffectTag],
    ) -> None:
        act_type = str(action.get("type") or "").strip().lower()
        target = str(action.get("target") or ui_context.get("element_name") or "").strip()
        text = str(action.get("text") or "").strip()
        window = str(ui_context.get("window_title") or action.get("window") or "").strip()

        # Защита исключённых окон («не трогай таблицу»)
        for probe in (window, target):
            if pat := grant.matches_excluded_target(probe):
                raise PolicyViolationError(f"UI Automation: окно/элемент «{probe}» защищено ограничением ({pat})")

        # Защита от обхода do_not_send кликом по кнопке «Отправить» или нажатием Enter в окне чата/почты
        if EffectTag.COMM_SEND in denied_effects or EffectTag.TEL_DIAL in denied_effects:
            if act_type == "click" and _UI_SEND_BUTTON_RE.search(target):
                raise PolicyViolationError(f"UI Automation: клик по «{target}» заблокирован ограничением do_not_send")
            if act_type == "key" and text.lower() in ("enter", "return", "ctrl+enter"):
                if _UI_MESSENGER_WINDOW_RE.search(window) or _UI_SEND_BUTTON_RE.search(target):
                    raise PolicyViolationError("UI Automation: нажатие Enter в окне мессенджера заблокировано do_not_send")

    @staticmethod
    def inspect_telethon(
        op_name: str,
        args: dict[str, Any],
        denied_effects: frozenset[EffectTag],
    ) -> None:
        if EffectTag.COMM_SEND in denied_effects and any(k in op_name for k in ("send", "forward", "reply")):
            raise PolicyViolationError("Telethon: отправка заблокирована ограничением do_not_send")
        if EffectTag.READ_MSG_ACK in denied_effects and (
            "ack" in op_name or "mark_read" in op_name or args.get("mark_read") is True
        ):
            raise PolicyViolationError("Telethon: отметка о прочтении (две галочки) заблокирована ограничением владельца")

    @staticmethod
    def inspect_android(
        op_name: str,
        args: dict[str, Any],
        denied_effects: frozenset[EffectTag],
    ) -> None:
        intent_action = str(args.get("intent_action") or "").upper()
        if EffectTag.TEL_DIAL in denied_effects and (
            op_name == "phone.dial" or "ACTION_CALL" in intent_action
        ):
            raise PolicyViolationError("Android: реальный телефонный вызов (ACTION_CALL) заблокирован")
        if EffectTag.COMM_SEND in denied_effects and ("sms" in op_name or "send" in op_name):
            raise PolicyViolationError("Android: внешняя отправка сообщения заблокирована")
