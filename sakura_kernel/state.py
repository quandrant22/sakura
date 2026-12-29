"""sakura_kernel/state.py — Канонический TaskState, дельта-редуктор и SQLite WAL хранилище.

Инварианты безопасности:
  1. Любое изменение цели, параметра, адресата или отмена атомарно увеличивает `version` (+1).
  2. Подтверждение валидно ТОЛЬКО если `confirmed_version == version` (смена «маме» -> «папе»
     или «отбой» мгновенно аннулирует прежнее подтверждение и отложенные триггеры `bound_version`).
  3. Запреты (`constraints`) накапливаются МОНОТОННО между ходами диалога: LLM не может «забыть»
     запрет при перезаписи слотов. Снятие запрета требует `revoke_constraint_ids` И дословной
     разрешающей цитаты владельца в текущей реплике.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Optional


class StrEnumCompat(str, Enum):
    """Совместимый StrEnum для Python 3.11+ и 3.14+."""

    def __str__(self) -> str:
        return str(self.value)


class Illocution(StrEnumCompat):
    DIRECTIVE = "directive"           # Прямая или вежливо-косвенная просьба («можешь набрать…»)
    INDIRECT_NEED = "indirect_need"   # Косвенная жалоба/нужда («телефон садится, а мне выходить»)
    EXPRESSIVE_VENT = "vent"          # Спуск пара, мат-гипербола, сарказм («снеси нахуй проект»)
    COMMISSIVE_SELF = "self_plan"     # Планы самого владельца в 1-м лице («потом позвоню…»)
    NARRATIVE_QUOTE = "narrative"     # Пересказ, цитата, гипотетика («если я удалю…»)
    EPISTEMIC_QUERY = "query"         # Информационный или мета-вопрос («а ты умеешь звонить?»)
    REPAIR_OR_ABORT = "repair_abort"  # Поправка параметра, смена адресата или «отбой»


class Commitment(StrEnumCompat):
    COMMITTED = "committed"           # Реальное намерение изменить состояние мира сейчас
    TENTATIVE = "tentative"           # Размышление вслух / прикидка вариантов
    NON_LITERAL = "non_literal"       # Ирония, гипербола, метафора, спуск пара
    AMBIGUOUS_ASR = "ambiguous_asr"   # Подозрение на искажение частицы «не» или обрыв ASR


class Affect(StrEnumCompat):
    CALM = "calm"
    HURRIED = "hurried"
    FRUSTRATED = "frustrated"
    JOKING = "joking"


class BlastRadius(StrEnumCompat):
    R0_READ = "R0"                    # Чистое чтение без внешних следов
    R1_REVERSIBLE = "R1"              # Мгновенно обратимые локальные действия и черновики
    R2_STATEFUL_LOCAL = "R2"          # Изменение локального состояния (будильник, файлы, процессы)
    R3_EXTERNAL_DESTRUCTIVE = "R3"    # Внешний мир и деструктив (звонок, отправка, удаление, питание)

    @property
    def rank(self) -> int:
        return _RADIUS_RANK[self]

    def __le__(self, other: object) -> bool:
        if isinstance(other, BlastRadius):
            return self.rank <= other.rank
        return NotImplemented

    def __lt__(self, other: object) -> bool:
        if isinstance(other, BlastRadius):
            return self.rank < other.rank
        return NotImplemented

    def __ge__(self, other: object) -> bool:
        if isinstance(other, BlastRadius):
            return self.rank >= other.rank
        return NotImplemented

    def __gt__(self, other: object) -> bool:
        if isinstance(other, BlastRadius):
            return self.rank > other.rank
        return NotImplemented


_RADIUS_RANK = {
    BlastRadius.R0_READ: 0,
    BlastRadius.R1_REVERSIBLE: 1,
    BlastRadius.R2_STATEFUL_LOCAL: 2,
    BlastRadius.R3_EXTERNAL_DESTRUCTIVE: 3,
}


class EffectTag(StrEnumCompat):
    READ_LOCAL = "read_local"
    READ_WEB = "read_web"
    READ_MSG_SILENT = "read_msg_silent"   # Чтение чата без постановки двух галочек
    READ_MSG_ACK = "read_msg_ack"         # Постановка отметки о прочтении
    STAGE_DRAFT = "stage_draft"           # Создание локального черновика / карточки
    WRITE_FILE = "write_file"
    DELETE_FILE = "delete_file"
    APP_CONTROL = "app_control"           # Фокус окна, громкость, медиа
    APP_TERMINATE = "app_terminate"       # Закрытие окна / завершение процесса
    ALARM_MUTATE = "alarm_mutate"         # Установка / удаление будильника или таймера
    EXEC_SHELL = "exec_shell"
    UI_SYNTHETIC_INPUT = "ui_input"
    COMM_SEND = "comm_send"               # Внешняя отправка (Telegram / SMS / Email)
    TEL_DIAL = "tel_dial"                 # Реальный телефонный вызов (ACTION_CALL)
    POWER_MUTATE = "power_mutate"         # Выключение / перезагрузка / сон ПК


class TaskStatus(StrEnumCompat):
    COMPILING = "compiling"
    CLARIFYING = "clarifying"
    DRAFTING = "drafting"             # Черновик подготовлен, задача открыта для правок/разрешения отправки
    AWAITING_CONFIRM = "awaiting_confirm"
    DEFERRED = "deferred"
    EXECUTING = "executing"
    COMPLETED = "completed"
    ABORTED = "aborted"


TERMINAL_STATUSES = frozenset({TaskStatus.COMPLETED, TaskStatus.ABORTED})


@dataclass(frozen=True)
class Provenance:
    turn_id: str
    source_channel: str               # "telegram" | "voice:laptop" | "voice:pc" | "voice:phone"
    utterance_span: str               # Дословная подстрока из реплики владельца
    timestamp_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    asr_min_conf: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_id": self.turn_id,
            "source_channel": self.source_channel,
            "utterance_span": self.utterance_span,
            "timestamp_ms": self.timestamp_ms,
            "asr_min_conf": self.asr_min_conf,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Provenance":
        return cls(
            turn_id=str(raw.get("turn_id") or ""),
            source_channel=str(raw.get("source_channel") or ""),
            utterance_span=str(raw.get("utterance_span") or ""),
            timestamp_ms=int(raw.get("timestamp_ms") or 0),
            asr_min_conf=float(raw["asr_min_conf"]) if raw.get("asr_min_conf") is not None else None,
        )


@dataclass(frozen=True)
class SlotValue:
    value: Any
    provenance: Provenance
    superseded_values: tuple[Any, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "provenance": self.provenance.to_dict(),
            "superseded_values": list(self.superseded_values),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SlotValue":
        return cls(
            value=raw.get("value"),
            provenance=Provenance.from_dict(raw.get("provenance") or {}),
            superseded_values=tuple(raw.get("superseded_values") or ()),
        )


@dataclass(frozen=True)
class ConstraintSpec:
    id: str
    denied_effects: frozenset[EffectTag]
    target_pattern: Optional[str] = None      # Напр. «не трогай таблицу» -> "excel|xlsx|таблиц"
    max_radius: Optional[BlastRadius] = None
    temporal_scope: str = "task"              # "task" | "session" | "until_revoked"
    label: str = ""
    provenance: Optional[Provenance] = None
    active: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "denied_effects": sorted(e.value for e in self.denied_effects),
            "target_pattern": self.target_pattern,
            "max_radius": self.max_radius.value if self.max_radius else None,
            "temporal_scope": self.temporal_scope,
            "label": self.label,
            "provenance": self.provenance.to_dict() if self.provenance else None,
            "active": self.active,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ConstraintSpec":
        return cls(
            id=str(raw.get("id") or f"c_{uuid.uuid4().hex[:8]}"),
            denied_effects=frozenset(EffectTag(e) for e in (raw.get("denied_effects") or ())),
            target_pattern=raw.get("target_pattern"),
            max_radius=BlastRadius(raw["max_radius"]) if raw.get("max_radius") else None,
            temporal_scope=str(raw.get("temporal_scope") or "task"),
            label=str(raw.get("label") or ""),
            provenance=Provenance.from_dict(raw["provenance"]) if raw.get("provenance") else None,
            active=bool(raw.get("active", True)),
        )


@dataclass(frozen=True)
class DeferCondition:
    trigger_kind: str                 # "device_online" | "at_desk" | "wall_time"
    target: str                       # "pc" | "2026-12-30T07:30:00+03:00"
    bound_version: int                # Версия TaskState на момент постановки в очередь

    def to_dict(self) -> dict[str, Any]:
        return {
            "trigger_kind": self.trigger_kind,
            "target": self.target,
            "bound_version": self.bound_version,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "DeferCondition":
        return cls(
            trigger_kind=str(raw["trigger_kind"]),
            target=str(raw["target"]),
            bound_version=int(raw["bound_version"]),
        )


@dataclass(frozen=True)
class TaskState:
    task_id: str
    source_channel: str
    version: int
    status: TaskStatus
    illocution: Illocution
    commitment: Commitment
    affect: Affect
    route: str                        # "none" | "builtin" | "agent_tier2"
    goal_summary: str
    action_id: Optional[str] = None
    target_device: Optional[str] = None
    params: dict[str, SlotValue] = field(default_factory=dict)
    constraints: tuple[ConstraintSpec, ...] = ()
    defer: Optional[DeferCondition] = None
    confirmed_version: Optional[int] = None
    clarification_question: Optional[str] = None
    applied_rule_ids: tuple[str, ...] = ()
    created_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    updated_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))

    def is_confirmed(self) -> bool:
        return (
            self.confirmed_version is not None
            and self.confirmed_version == self.version
            and self.status not in TERMINAL_STATUSES
        )

    def is_defer_valid(self) -> bool:
        return (
            self.defer is not None
            and self.defer.bound_version == self.version
            and self.status == TaskStatus.DEFERRED
        )

    def active_constraints(self) -> tuple[ConstraintSpec, ...]:
        return tuple(c for c in self.constraints if c.active)

    def denied_effects(self) -> frozenset[EffectTag]:
        acc: set[EffectTag] = set()
        for c in self.constraints:
            if c.active:
                acc.update(c.denied_effects)
        return frozenset(acc)

    def clean_params(self) -> dict[str, Any]:
        return {k: sv.value for k, sv in self.params.items()}

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "source_channel": self.source_channel,
            "version": self.version,
            "status": self.status.value,
            "illocution": self.illocution.value,
            "commitment": self.commitment.value,
            "affect": self.affect.value,
            "route": self.route,
            "goal_summary": self.goal_summary,
            "action_id": self.action_id,
            "target_device": self.target_device,
            "params": {k: v.to_dict() for k, v in self.params.items()},
            "constraints": [c.to_dict() for c in self.constraints],
            "defer": self.defer.to_dict() if self.defer else None,
            "confirmed_version": self.confirmed_version,
            "clarification_question": self.clarification_question,
            "applied_rule_ids": list(self.applied_rule_ids),
            "created_at_ms": self.created_at_ms,
            "updated_at_ms": self.updated_at_ms,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TaskState":
        return cls(
            task_id=str(raw["task_id"]),
            source_channel=str(raw.get("source_channel") or "default"),
            version=int(raw["version"]),
            status=TaskStatus(raw["status"]),
            illocution=Illocution(raw["illocution"]),
            commitment=Commitment(raw["commitment"]),
            affect=Affect(raw.get("affect") or "calm"),
            route=str(raw.get("route") or "none"),
            goal_summary=str(raw.get("goal_summary") or ""),
            action_id=raw.get("action_id"),
            target_device=raw.get("target_device"),
            params={k: SlotValue.from_dict(v) for k, v in (raw.get("params") or {}).items()},
            constraints=tuple(ConstraintSpec.from_dict(c) for c in (raw.get("constraints") or ())),
            defer=DeferCondition.from_dict(raw["defer"]) if raw.get("defer") else None,
            confirmed_version=int(raw["confirmed_version"]) if raw.get("confirmed_version") is not None else None,
            clarification_question=raw.get("clarification_question"),
            applied_rule_ids=tuple(raw.get("applied_rule_ids") or ()),
            created_at_ms=int(raw.get("created_at_ms") or 0),
            updated_at_ms=int(raw.get("updated_at_ms") or 0),
        )


@dataclass(frozen=True)
class IntentPatch:
    """Типизированная дельта состояния от компилятора Tier 1."""

    illocution: Illocution = Illocution.EPISTEMIC_QUERY
    commitment: Commitment = Commitment.COMMITTED
    affect: Affect = Affect.CALM
    route: Optional[str] = None               # "none" | "builtin" | "agent_tier2" (None = сохранить текущий при правке)
    goal_summary: Optional[str] = None
    action_id: Optional[str] = None
    target_device: Optional[str] = None
    set_params: dict[str, Any] = field(default_factory=dict)
    clear_params: tuple[str, ...] = ()
    add_constraints: tuple[ConstraintSpec, ...] = ()
    revoke_constraint_ids: tuple[str, ...] = ()
    revoke_quote: str = ""                    # Обязательная дословная цитата разрешения из текущей реплики
    defer_trigger_kind: Optional[str] = None
    defer_target: Optional[str] = None
    clear_defer: bool = False
    clarification_question: Optional[str] = None
    abort_task: bool = False
    confirm_current: bool = False
    deny_current: bool = False
    continues_active_task: bool = False
    applied_rule_ids: tuple[str, ...] = ()


# Явные маркеры снятия запрета владельцем (не должно быть «не» непосредственно перед глаголом)
_EXPLICIT_ALLOW_RE = re.compile(
    r"(?<!не\s)(?<!ни\s)\b(?:"
    r"теперь\s+(?:можешь\s+|можно\s+)?(?:отправ\w*|звон\w*|удал\w*|закры\w*)"
    r"|можешь\s+отправ\w*|ладно[,\s]+отправ\w*|давай[,\s]+отправ\w*"
    r"|вс[её]\s+же\s+отправ\w*|разрешаю\s+\w+|сними\s+запрет"
    r")\b",
    re.IGNORECASE,
)


def _can_revoke_constraint(revoke_quote: str, utterance: str) -> bool:
    """Проверить, что снятие запрета опирается на реальное прямое разрешение в текущей фразе."""
    q = (revoke_quote or "").strip().lower()
    u = (utterance or "").strip().lower()
    if len(q) < 4 or q not in u:
        return False
    return bool(_EXPLICIT_ALLOW_RE.search(u))


def reduce_task_state(
    prior: Optional[TaskState],
    patch: IntentPatch,
    provenance: Provenance,
    utterance: str,
) -> TaskState:
    """Чистый детерминированный редуктор TaskState."""
    now_ms = provenance.timestamp_ms or int(time.time() * 1000)

    # Перенос session/until_revoked запретов даже в новую задачу того же канала
    inherited_constraints: list[ConstraintSpec] = []
    if prior is not None:
        for c in prior.constraints:
            if c.active and c.temporal_scope in ("session", "until_revoked"):
                inherited_constraints.append(c)

    reuse_prior = (
        prior is not None
        and prior.status not in TERMINAL_STATUSES
        and (
            patch.continues_active_task
            or patch.abort_task
            or patch.confirm_current
            or patch.deny_current
            or patch.illocution == Illocution.REPAIR_OR_ABORT
        )
    )

    if not reuse_prior:
        task_id = f"tsk_{uuid.uuid4().hex[:12]}"
        base_constraints = list(inherited_constraints)
        for nc in patch.add_constraints:
            with_prov = replace(nc, provenance=nc.provenance or provenance)
            if not any(
                ec.denied_effects == with_prov.denied_effects
                and ec.target_pattern == with_prov.target_pattern
                and ec.active
                for ec in base_constraints
            ):
                base_constraints.append(with_prov)

        params = {
            k: SlotValue(value=v, provenance=provenance)
            for k, v in patch.set_params.items()
            if v is not None and v != ""
        }
        version = 1
        if patch.abort_task or patch.deny_current:
            status = TaskStatus.ABORTED
        elif patch.clarification_question:
            status = TaskStatus.CLARIFYING
        elif patch.defer_trigger_kind and patch.defer_target:
            status = TaskStatus.DEFERRED
        elif (patch.route or "none") == "none":
            status = TaskStatus.COMPLETED
        else:
            status = TaskStatus.COMPILING

        defer = (
            DeferCondition(patch.defer_trigger_kind, patch.defer_target, bound_version=version)
            if (patch.defer_trigger_kind and patch.defer_target and status != TaskStatus.ABORTED)
            else None
        )
        return TaskState(
            task_id=task_id,
            source_channel=provenance.source_channel,
            version=version,
            status=status,
            illocution=patch.illocution,
            commitment=patch.commitment,
            affect=patch.affect,
            route=patch.route or "none",
            goal_summary=patch.goal_summary or "",
            action_id=patch.action_id,
            target_device=patch.target_device,
            params=params,
            constraints=tuple(base_constraints),
            defer=defer,
            confirmed_version=None,
            clarification_question=patch.clarification_question,
            applied_rule_ids=patch.applied_rule_ids,
            created_at_ms=now_ms,
            updated_at_ms=now_ms,
        )

    assert prior is not None

    # 1. Аварийная отмена или явный отказ («отбой», «нет», «отмена»)
    if patch.abort_task or patch.deny_current:
        return replace(
            prior,
            version=prior.version + 1,
            status=TaskStatus.ABORTED,
            illocution=Illocution.REPAIR_OR_ABORT,
            confirmed_version=None,
            clarification_question=None,
            updated_at_ms=now_ms,
        )

    # 2. Чистое подтверждение ТЕКУЩЕЙ версии без изменения параметров/цели
    mutates_payload = bool(
        patch.set_params
        or patch.clear_params
        or (patch.action_id and patch.action_id != prior.action_id)
        or (patch.target_device and patch.target_device != prior.target_device)
        or patch.add_constraints
    )
    if patch.confirm_current and not mutates_payload:
        next_status = TaskStatus.DEFERRED if prior.defer is not None else TaskStatus.COMPILING
        return replace(
            prior,
            status=next_status,
            confirmed_version=prior.version,
            clarification_question=None,
            updated_at_ms=now_ms,
        )

    # 3. Мутация активной задачи -> ВСЕГДА version + 1 (аннулирует старые confirm и bound_version!)
    new_version = prior.version + 1
    new_params = dict(prior.params)
    for ck in patch.clear_params:
        new_params.pop(ck, None)
    for k, val in patch.set_params.items():
        if val is None or val == "":
            continue
        old_slot = new_params.get(k)
        if old_slot is not None and old_slot.value != val:
            superseded = (*old_slot.superseded_values, old_slot.value)
        elif old_slot is not None:
            superseded = old_slot.superseded_values
        else:
            superseded = ()
        new_params[k] = SlotValue(value=val, provenance=provenance, superseded_values=superseded)

    # Монотонное объединение запретов
    allow_revoke = bool(patch.revoke_constraint_ids) and _can_revoke_constraint(patch.revoke_quote, utterance)
    revoke_set = set(patch.revoke_constraint_ids) if allow_revoke else set()
    merged_constraints: list[ConstraintSpec] = []
    for c in prior.constraints:
        if c.id in revoke_set:
            merged_constraints.append(replace(c, active=False))
        else:
            merged_constraints.append(c)
    for nc in patch.add_constraints:
        with_prov = replace(nc, provenance=nc.provenance or provenance)
        if not any(
            ec.denied_effects == with_prov.denied_effects
            and ec.target_pattern == with_prov.target_pattern
            and ec.active
            for ec in merged_constraints
        ):
            merged_constraints.append(with_prov)

    new_action = patch.action_id if patch.action_id is not None else prior.action_id
    new_device = patch.target_device if patch.target_device is not None else prior.target_device
    new_route = patch.route if patch.route is not None else prior.route
    new_goal = patch.goal_summary if patch.goal_summary else prior.goal_summary

    # Отложенное условие: если задача была отложена и владелец поправил параметр
    # («лучше папе»), перепривязывать defer можно только если она НЕ требовала нового confirm;
    # старый bound_version автоматически устареет, если явно не перевыпущен после проверки PolicyGate.
    if patch.clear_defer:
        new_defer = None
    elif patch.defer_trigger_kind and patch.defer_target:
        new_defer = DeferCondition(patch.defer_trigger_kind, patch.defer_target, bound_version=new_version)
    else:
        new_defer = prior.defer  # Внимание: prior.defer.bound_version < new_version -> не сработает без переподтверждения!

    if patch.clarification_question:
        new_status = TaskStatus.CLARIFYING
    elif new_defer is not None and new_defer.bound_version == new_version:
        new_status = TaskStatus.DEFERRED
    else:
        new_status = TaskStatus.COMPILING

    eff_illocution = (
        prior.illocution
        if (patch.illocution == Illocution.REPAIR_OR_ABORT and prior.illocution in (Illocution.DIRECTIVE, Illocution.INDIRECT_NEED))
        else patch.illocution
    )

    return TaskState(
        task_id=prior.task_id,
        source_channel=prior.source_channel,
        version=new_version,
        status=new_status,
        illocution=eff_illocution,
        commitment=patch.commitment,
        affect=patch.affect,
        route=new_route,
        goal_summary=new_goal,
        action_id=new_action,
        target_device=new_device,
        params=new_params,
        constraints=tuple(merged_constraints),
        defer=new_defer,
        confirmed_version=None,  # Сброс: старое подтверждение недействительно для новой версии!
        clarification_question=patch.clarification_question,
        applied_rule_ids=tuple(dict.fromkeys((*prior.applied_rule_ids, *patch.applied_rule_ids))),
        created_at_ms=prior.created_at_ms,
        updated_at_ms=now_ms,
    )


class TaskStore:
    """Потокобезопасное SQLite WAL хранилище канонических состояний TaskState."""

    def __init__(self, db_path: str = "memory/sakura_kernel.db"):
        self._db_path = db_path
        self._lock = threading.RLock()
        if db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(db_path)) or ".", exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;

                CREATE TABLE IF NOT EXISTS task_states (
                    task_id        TEXT PRIMARY KEY,
                    source_channel TEXT NOT NULL,
                    version        INTEGER NOT NULL,
                    status         TEXT NOT NULL,
                    defer_kind     TEXT,
                    defer_target   TEXT,
                    updated_at_ms  INTEGER NOT NULL,
                    payload_json   TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ts_source
                    ON task_states(source_channel, updated_at_ms DESC);
                CREATE INDEX IF NOT EXISTS idx_ts_defer
                    ON task_states(status, defer_kind, defer_target);
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _save_locked(self, state: TaskState) -> TaskState:
        payload = json.dumps(state.to_dict(), ensure_ascii=False)
        d_kind = state.defer.trigger_kind if state.defer else None
        d_target = state.defer.target if state.defer else None
        self._conn.execute(
            """
            INSERT INTO task_states (
                task_id, source_channel, version, status,
                defer_kind, defer_target, updated_at_ms, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                version       = excluded.version,
                status        = excluded.status,
                defer_kind    = excluded.defer_kind,
                defer_target  = excluded.defer_target,
                updated_at_ms = excluded.updated_at_ms,
                payload_json  = excluded.payload_json
            """,
            (
                state.task_id,
                state.source_channel,
                state.version,
                state.status.value,
                d_kind,
                d_target,
                state.updated_at_ms,
                payload,
            ),
        )
        self._conn.commit()
        return state

    def save(self, state: TaskState) -> TaskState:
        with self._lock:
            return self._save_locked(state)

    def get(self, task_id: str) -> Optional[TaskState]:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM task_states WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            return TaskState.from_dict(json.loads(row["payload_json"])) if row else None

    def latest_for_source(self, source_channel: str, *, include_terminal: bool = False) -> Optional[TaskState]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM task_states WHERE source_channel = ? ORDER BY updated_at_ms DESC LIMIT 5",
                (source_channel,),
            ).fetchall()
            for r in rows:
                st = TaskState.from_dict(json.loads(r["payload_json"]))
                if include_terminal or st.status not in TERMINAL_STATUSES:
                    return st
            return None

    def apply(
        self,
        source_channel: str,
        patch: IntentPatch,
        provenance: Provenance,
        utterance: str,
    ) -> TaskState:
        with self._lock:
            prior = self.latest_for_source(source_channel, include_terminal=True)
            updated = reduce_task_state(prior, patch, provenance, utterance)
            return self._save_locked(updated)

    def transition_status(self, task_id: str, expected_version: int, new_status: TaskStatus) -> Optional[TaskState]:
        """Атомарный CAS-переход статуса (возвращает None при рассинхроне версии)."""
        with self._lock:
            cur = self.get(task_id)
            if cur is None or cur.version != expected_version or cur.status in TERMINAL_STATUSES:
                return None
            updated = replace(cur, status=new_status, updated_at_ms=int(time.time() * 1000))
            return self._save_locked(updated)

    def confirm_version(self, task_id: str, expected_version: int) -> Optional[TaskState]:
        """Атомарно зафиксировать подтверждение ТОЛЬКО для ожидаемой версии."""
        with self._lock:
            cur = self.get(task_id)
            if cur is None or cur.version != expected_version or cur.status in TERMINAL_STATUSES:
                return None
            next_status = TaskStatus.DEFERRED if cur.defer is not None else TaskStatus.COMPILING
            new_defer = (
                DeferCondition(cur.defer.trigger_kind, cur.defer.target, bound_version=cur.version)
                if cur.defer is not None
                else None
            )
            updated = replace(
                cur,
                status=next_status,
                confirmed_version=expected_version,
                defer=new_defer,
                clarification_question=None,
                updated_at_ms=int(time.time() * 1000),
            )
            return self._save_locked(updated)

    def abort_active(self, source_channel: Optional[str] = None) -> list[TaskState]:
        """Аварийный Kill-Switch: отменить активные/ожидающие/отложенные задачи (version + 1)."""
        with self._lock:
            if source_channel:
                rows = self._conn.execute(
                    "SELECT payload_json FROM task_states WHERE source_channel = ? AND status NOT IN ('completed', 'aborted')",
                    (source_channel,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT payload_json FROM task_states WHERE status NOT IN ('completed', 'aborted')",
                ).fetchall()
            aborted: list[TaskState] = []
            now_ms = int(time.time() * 1000)
            for r in rows:
                cur = TaskState.from_dict(json.loads(r["payload_json"]))
                nxt = replace(
                    cur,
                    version=cur.version + 1,
                    status=TaskStatus.ABORTED,
                    confirmed_version=None,
                    clarification_question=None,
                    updated_at_ms=now_ms,
                )
                self._save_locked(nxt)
                aborted.append(nxt)
            return aborted

    def claim_due_deferred(self, trigger_kind: str, target: str) -> list[TaskState]:
        """Извлечь отложенные задачи (например after='pc'), строго проверяя bound_version == version."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM task_states WHERE status = 'deferred' AND defer_kind = ? AND defer_target = ?",
                (trigger_kind, target),
            ).fetchall()
            ready: list[TaskState] = []
            for r in rows:
                st = TaskState.from_dict(json.loads(r["payload_json"]))
                if st.is_defer_valid():
                    ready.append(st)
            return ready
