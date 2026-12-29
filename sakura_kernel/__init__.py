"""sakura_kernel — Чистое когнитивное ядро Сакуры v4 (Clean-Room Transplant).

Архитектурные слои:
  • state.py       — канонический версионированный TaskState, IntentPatch-редуктор и SQLite WAL;
  • reflex.py      — спинномозговой Tier 0 (<=25 рефлексов + Kill-Switch) и голосовой слой 0.5 (ASR);
  • policy_gate.py — объектно-мандатный предохранитель (Прагматика × BlastRadius + CapabilityGrant);
  • compiler.py    — Tier-1 компилятор прагматики, слотов, русских поправок, времени и запретов;
  • learning.py    — эпизодическая память, неявный Undo-сигнал, карантин SHADOW и откат /why;
  • runtime.py     — единая точка входа TurnEnvelope + защищённый цикл универсального агента Tier 2;
  • integration.py — боевой мост для adapters/telegram.py, adapters/ws.py, llm.py и computer_use.py.
"""

from sakura_kernel.compiler import (
    PragmaticCompiler,
    compile_deterministic,
    extract_explicit_constraints,
    normalize_russian_time,
)
from sakura_kernel.learning import EpisodicLearningEngine, LearnedRule
from sakura_kernel.policy_gate import (
    CapabilityGrant,
    GateDecision,
    PolicyGate,
    PolicyViolationError,
    StaleTaskVersionError,
    profile_for_action,
)
from sakura_kernel.reflex import (
    NegationAnomaly,
    ReflexHit,
    ReflexLayer,
    SpokenGraceWindow,
    TurnCoalescer,
    detect_asr_negation_anomaly,
)
from sakura_kernel.runtime import CognitiveKernel, KernelOutcome, TurnEnvelope
from sakura_kernel.state_bus import StateBus
from sakura_kernel.state import (
    Affect,
    BlastRadius,
    Commitment,
    ConstraintSpec,
    DeferCondition,
    EffectTag,
    Illocution,
    IntentPatch,
    Provenance,
    SlotValue,
    TaskState,
    TaskStatus,
    TaskStore,
    reduce_task_state,
)

__all__ = [
    "Affect",
    "BlastRadius",
    "CapabilityGrant",
    "CognitiveKernel",
    "Commitment",
    "ConstraintSpec",
    "DeferCondition",
    "EffectTag",
    "EpisodicLearningEngine",
    "GateDecision",
    "Illocution",
    "IntentPatch",
    "KernelOutcome",
    "LearnedRule",
    "NegationAnomaly",
    "PolicyGate",
    "PolicyViolationError",
    "PragmaticCompiler",
    "Provenance",
    "ReflexHit",
    "ReflexLayer",
    "SlotValue",
    "SpokenGraceWindow",
    "StaleTaskVersionError",
    "StateBus",
    "TaskState",
    "TaskStatus",
    "TaskStore",
    "TurnCoalescer",
    "TurnEnvelope",
    "compile_deterministic",
    "detect_asr_negation_anomaly",
    "extract_explicit_constraints",
    "normalize_russian_time",
    "profile_for_action",
    "reduce_task_state",
]
