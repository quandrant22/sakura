"""sakura_kernel/learning.py — Самообучение, «эффект удивления», карантин SHADOW и прозрачность /why.

Архитектурная защита от деградации памяти и «душного ассистента»:
  1. Неявный сигнал обратной связи (60-секундный Undo / Friction Detector): отмена или ручной откат
     действия владельцем ставит оценку -1.0 и немедленно понижает ошибочный паттерн.
  2. Никакого прямого выхода ночных выводов в эфир: каждая выученная привычка рождается в статусе
     `SHADOW` и обязана МОЛЧА угадать намерение владельца минимум в 3 реальных ситуациях с точностью
     >= 75% и 0 откатов, прежде чем перейти в `ACTIVE`. Неподтверждённые за 14 дней удаляются (GC).
  3. «Эффект удивления» ограничен строго радиусом `R0_READ` / `STAGE_DRAFT` (фоновая подготовка
     черновиков и сводок без единого несанкционированного внешнего действия R2/R3!).
  4. 100% прозрачность и мгновенный вечный откат: `/why` («С чего ты это взяла?») называет правило
     и исходные эпизоды, а «Больше так не делай» ставит вечный надгробный камень `revoked_by_owner = 1`.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Optional


UNDO_WINDOW_MS = 60_000           # 60 секунд после действия Сакуры для детекта немедленного отката
SHADOW_MIN_TRIALS = 3             # Минимум молчаливых проверок в бою перед выходом из карантина
SHADOW_MIN_PRECISION = 0.75       # Порог точности теневых предсказаний
SHADOW_TTL_MS = 14 * 86_400_000   # 14 суток на подтверждение гипотезы, иначе сборка мусора
MIN_OCCURRENCES_TO_CANDIDATE = 3  # Сколько раз паттерн должен повториться до создания SHADOW-правила
BASE_PROACTIVE_COOLDOWN_S = 14_400  # Базовый интервал проактивной предподготовки: 4 часа

_WHY_QUERY_RE = re.compile(
    r"^\s*(?:/why\b|с\s+чего\s+ты\s+это\s+взяла|почему\s+ты\s+так\s+решила|откуда\s+этот\s+вывод)",
    re.IGNORECASE,
)
_REVOKE_RULE_RE = re.compile(
    r"^\s*(?:больше\s+так\s+не\s+делай|не\s+предлагай\s+это\s+больше|забудь\s+эту\s+привычку|отключи\s+это\s+правило)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class LearnedRule:
    rule_id: str
    situation_fp: str                 # Отпечаток контекста (напр. "at_desk:evening:vscode")
    goal_key: str                     # Ключ задачи/рецепта (напр. "prep_draft:смета")
    status: str                       # "shadow" | "active" | "disabled_backoff" | "revoked"
    because_summary: str
    skill_markdown: str               # Дистиллированный рецепт SKILL.md для ускорения Tier 2
    provenance_episodes: tuple[str, ...]
    shadow_trials: int
    shadow_hits: int
    undo_count: int
    ignore_streak: int
    cooldown_s: int
    last_fired_ms: int
    revoked_by_owner: bool
    created_at_ms: int

    @property
    def shadow_precision(self) -> float:
        return (self.shadow_hits / self.shadow_trials) if self.shadow_trials > 0 else 0.0


class EpisodicLearningEngine:
    """Контур эпизодической памяти, неявного вознаграждения и теневой эволюции скиллов."""

    def __init__(self, db_path: str = "memory/sakura_kernel.db"):
        self._db_path = db_path
        self._lock = threading.RLock()
        if db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(db_path)) or ".", exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._last_applied_rule_by_source: dict[str, str] = {}
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;

                CREATE TABLE IF NOT EXISTS episodes (
                    episode_id     TEXT PRIMARY KEY,
                    source_channel TEXT NOT NULL,
                    situation_fp   TEXT NOT NULL,
                    goal_key       TEXT NOT NULL,
                    action_id      TEXT,
                    utterance      TEXT NOT NULL,
                    trajectory_json TEXT NOT NULL,
                    applied_rules  TEXT NOT NULL,
                    reward         REAL NOT NULL DEFAULT 0.0,
                    consolidated   INTEGER NOT NULL DEFAULT 0,
                    created_at_ms  INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ep_source_ts
                    ON episodes(source_channel, created_at_ms DESC);
                CREATE INDEX IF NOT EXISTS idx_ep_pattern
                    ON episodes(situation_fp, goal_key);

                CREATE TABLE IF NOT EXISTS learned_rules (
                    rule_id             TEXT PRIMARY KEY,
                    situation_fp        TEXT NOT NULL,
                    goal_key            TEXT NOT NULL,
                    status              TEXT NOT NULL,
                    because_summary     TEXT NOT NULL,
                    skill_markdown      TEXT NOT NULL DEFAULT '',
                    provenance_json     TEXT NOT NULL,
                    shadow_trials       INTEGER NOT NULL DEFAULT 0,
                    shadow_hits         INTEGER NOT NULL DEFAULT 0,
                    undo_count          INTEGER NOT NULL DEFAULT 0,
                    ignore_streak       INTEGER NOT NULL DEFAULT 0,
                    cooldown_s          INTEGER NOT NULL DEFAULT 14400,
                    last_fired_ms       INTEGER NOT NULL DEFAULT 0,
                    revoked_by_owner    INTEGER NOT NULL DEFAULT 0,
                    created_at_ms       INTEGER NOT NULL,
                    UNIQUE(situation_fp, goal_key)
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def is_why_question(text: str) -> bool:
        return bool(_WHY_QUERY_RE.search(text or ""))

    @staticmethod
    def is_revoke_command(text: str) -> bool:
        return bool(_REVOKE_RULE_RE.search(text or ""))

    def record_episode(
        self,
        *,
        source_channel: str,
        situation_fp: str,
        goal_key: str,
        utterance: str,
        action_id: Optional[str] = None,
        trajectory: Optional[list[dict[str, Any]]] = None,
        applied_rule_ids: tuple[str, ...] = (),
        initial_reward: float = 0.2,
        now_ms: Optional[int] = None,
    ) -> str:
        """Записать выполненный эпизод и одновременно проверить теневые гипотезы (Shadow Mode)."""
        ts = int(time.time() * 1000) if now_ms is None else now_ms
        ep_id = f"ep_{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO episodes (
                    episode_id, source_channel, situation_fp, goal_key, action_id,
                    utterance, trajectory_json, applied_rules, reward, consolidated, created_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    ep_id,
                    source_channel,
                    situation_fp,
                    goal_key,
                    action_id,
                    (utterance or "")[:240],
                    json.dumps(trajectory or [], ensure_ascii=False),
                    json.dumps(list(applied_rule_ids)),
                    initial_reward,
                    ts,
                ),
            )
            if applied_rule_ids:
                self._last_applied_rule_by_source[source_channel] = applied_rule_ids[-1]
            # Обновляем счётчики молчаливых SHADOW-предсказаний для этого контекста!
            self._evaluate_shadows_locked(situation_fp, actual_goal_key=goal_key)
            self._conn.commit()
        return ep_id

    def observe_implicit_feedback(
        self,
        source_channel: str,
        signal: str,  # "undo" | "accept_clean" | "ignore_proactive"
        *,
        rule_id: Optional[str] = None,
        now_ms: Optional[int] = None,
    ) -> Optional[str]:
        """Обработать поведенческую реакцию владельца в 60-секундном окне после действия."""
        ts = int(time.time() * 1000) if now_ms is None else now_ms
        with self._lock:
            target_rule = rule_id or self._last_applied_rule_by_source.get(source_channel)

            if signal == "undo":
                row = self._conn.execute(
                    "SELECT episode_id, applied_rules, created_at_ms FROM episodes WHERE source_channel = ? ORDER BY created_at_ms DESC LIMIT 1",
                    (source_channel,),
                ).fetchone()
                if row and (ts - int(row["created_at_ms"])) <= UNDO_WINDOW_MS:
                    self._conn.execute(
                        "UPDATE episodes SET reward = -1.0 WHERE episode_id = ?",
                        (row["episode_id"],),
                    )
                    rules = json.loads(row["applied_rules"] or "[]")
                    for rid in rules:
                        self._penalize_rule_undo_locked(rid)
                    self._conn.commit()
                    return row["episode_id"]
                if target_rule:
                    self._penalize_rule_undo_locked(target_rule)
                    self._conn.commit()
                return None

            if signal == "accept_clean":
                row = self._conn.execute(
                    "SELECT episode_id FROM episodes WHERE source_channel = ? ORDER BY created_at_ms DESC LIMIT 1",
                    (source_channel,),
                ).fetchone()
                if row:
                    self._conn.execute("UPDATE episodes SET reward = 0.8 WHERE episode_id = ?", (row["episode_id"],))
                if target_rule:
                    self._conn.execute(
                        "UPDATE learned_rules SET ignore_streak = 0 WHERE rule_id = ?",
                        (target_rule,),
                    )
                self._conn.commit()
                return row["episode_id"] if row else None

            if signal == "ignore_proactive" and target_rule:
                r = self._conn.execute(
                    "SELECT ignore_streak, cooldown_s FROM learned_rules WHERE rule_id = ?",
                    (target_rule,),
                ).fetchone()
                if r:
                    streak = int(r["ignore_streak"]) + 1
                    new_cd = min(int(r["cooldown_s"]) * 4, 7 * 86_400)
                    new_status = "disabled_backoff" if streak >= 2 else "active"
                    self._conn.execute(
                        "UPDATE learned_rules SET ignore_streak = ?, cooldown_s = ?, status = ? WHERE rule_id = ?",
                        (streak, new_cd, new_status, target_rule),
                    )
                    self._conn.commit()
                return target_rule
        return None

    def _penalize_rule_undo_locked(self, rule_id: str) -> None:
        r = self._conn.execute(
            "SELECT undo_count FROM learned_rules WHERE rule_id = ?",
            (rule_id,),
        ).fetchone()
        if not r:
            return
        undos = int(r["undo_count"]) + 1
        # Два ручных отката подряд переводят правило обратно из ACTIVE в отключённое состояние
        if undos >= 2:
            self._conn.execute(
                "UPDATE learned_rules SET undo_count = ?, status = 'disabled_backoff' WHERE rule_id = ?",
                (undos, rule_id),
            )
        else:
            self._conn.execute(
                "UPDATE learned_rules SET undo_count = ? WHERE rule_id = ?",
                (undos, rule_id),
            )

    def _evaluate_shadows_locked(self, situation_fp: str, *, actual_goal_key: str) -> None:
        """Молча проверить все SHADOW-правила для данного контекста Situation."""
        rows = self._conn.execute(
            "SELECT * FROM learned_rules WHERE situation_fp = ? AND status = 'shadow' AND revoked_by_owner = 0",
            (situation_fp,),
        ).fetchall()
        for r in rows:
            trials = int(r["shadow_trials"]) + 1
            hits = int(r["shadow_hits"]) + (1 if r["goal_key"] == actual_goal_key else 0)
            undos = int(r["undo_count"])
            precision = hits / trials
            new_status = "shadow"
            if trials >= SHADOW_MIN_TRIALS:
                if precision >= SHADOW_MIN_PRECISION and undos == 0:
                    new_status = "active"
                elif trials >= 5 and precision < 0.4:
                    # Явно ложная корреляция — сразу удаляем, не копя мусор
                    self._conn.execute("DELETE FROM learned_rules WHERE rule_id = ?", (r["rule_id"],))
                    continue
            self._conn.execute(
                "UPDATE learned_rules SET shadow_trials = ?, shadow_hits = ?, status = ? WHERE rule_id = ?",
                (trials, hits, new_status, r["rule_id"]),
            )

    def consolidate_nightly(self, *, now_ms: Optional[int] = None) -> list[LearnedRule]:
        """Ночная рефлексия: сжать устойчивые успешные эпизоды в SHADOW-скиллы и почистить мусор."""
        ts = int(time.time() * 1000) if now_ms is None else now_ms
        created_or_updated: list[LearnedRule] = []
        with self._lock:
            # 1. Сборка мусора: удалить неподтверждённые за 14 суток SHADOW-гипотезы
            self._conn.execute(
                "DELETE FROM learned_rules WHERE status = 'shadow' AND (? - created_at_ms) > ?",
                (ts, SHADOW_TTL_MS),
            )

            # 2. Поиск повторяющихся положительных паттернов без ручного хардкода
            groups = self._conn.execute(
                """
                SELECT situation_fp, goal_key, COUNT(*) AS cnt
                FROM episodes
                WHERE reward >= 0.0 AND situation_fp != '' AND goal_key != ''
                GROUP BY situation_fp, goal_key
                HAVING COUNT(*) >= ?
                """,
                (MIN_OCCURRENCES_TO_CANDIDATE,),
            ).fetchall()

            for g in groups:
                sfp, gkey = g["situation_fp"], g["goal_key"]
                # Проверяем: не поставил ли владелец вечный запрет (revoked_by_owner = 1)!
                existing = self._conn.execute(
                    "SELECT * FROM learned_rules WHERE situation_fp = ? AND goal_key = ?",
                    (sfp, gkey),
                ).fetchone()
                if existing and int(existing["revoked_by_owner"]) == 1:
                    continue
                if existing:
                    continue

                # Проверяем, не было ли недавних откатов (reward < 0) в этой же паре
                neg = self._conn.execute(
                    "SELECT COUNT(*) AS bad FROM episodes WHERE situation_fp = ? AND goal_key = ? AND reward < 0",
                    (sfp, gkey),
                ).fetchone()
                if neg and int(neg["bad"]) > 0:
                    continue

                eps = self._conn.execute(
                    """
                    SELECT episode_id, utterance, trajectory_json
                    FROM episodes
                    WHERE situation_fp = ? AND goal_key = ? AND reward >= 0
                    ORDER BY created_at_ms DESC LIMIT 3
                    """,
                    (sfp, gkey),
                ).fetchall()
                prov_ids = [e["episode_id"] for e in eps]
                sample_utt = eps[0]["utterance"] if eps else gkey
                traj = json.loads(eps[0]["trajectory_json"] or "[]") if eps else []
                skill_md = self._distill_skill_markdown(gkey, sfp, traj)
                because = (
                    f"Заметила устойчивый паттерн ({g['cnt']} раза в контексте «{sfp}», "
                    f"пример: «{sample_utt[:80]}», эпизоды: {', '.join(prov_ids)})."
                )
                rid = f"rule_{uuid.uuid4().hex[:10]}"
                self._conn.execute(
                    """
                    INSERT INTO learned_rules (
                        rule_id, situation_fp, goal_key, status, because_summary,
                        skill_markdown, provenance_json, created_at_ms
                    ) VALUES (?, ?, ?, 'shadow', ?, ?, ?, ?)
                    """,
                    (rid, sfp, gkey, because, skill_md, json.dumps(prov_ids), ts),
                )
                rule_obj = self.get_rule(rid)
                if rule_obj is not None:
                    created_or_updated.append(rule_obj)

            self._conn.execute("UPDATE episodes SET consolidated = 1 WHERE consolidated = 0")
            self._conn.commit()
        return created_or_updated

    @staticmethod
    def _distill_skill_markdown(goal_key: str, situation_fp: str, trajectory: list[dict[str, Any]]) -> str:
        steps_lines = [f"- `{s.get('tool', 'step')}`: {str(s.get('summary', ''))[:80]}" for s in trajectory[:6]]
        body = "\n".join(steps_lines) if steps_lines else "- Подготовить R0-сводку / черновик без внешней отправки."
        return (
            f"---\nname: {goal_key}\ncontext: {situation_fp}\nmax_autonomy: R0_STAGE_DRAFT\n---\n"
            f"# Авто-выученный рецепт: {goal_key}\n{body}\n"
        )

    def propose_speculative_prep(
        self,
        situation_fp: str,
        *,
        source_channel: str = "telegram",
        now_ms: Optional[int] = None,
    ) -> Optional[LearnedRule]:
        """Вернуть подтверждённое ACTIVE-правило для ненавязчивой R0/черновой предподготовки («эффект удивления»)."""
        ts = int(time.time() * 1000) if now_ms is None else now_ms
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM learned_rules
                WHERE situation_fp = ? AND status = 'active' AND revoked_by_owner = 0
                ORDER BY shadow_hits DESC
                """,
                (situation_fp,),
            ).fetchall()
            for r in rows:
                rule = self._row_to_rule(r)
                if (ts - rule.last_fired_ms) >= (rule.cooldown_s * 1000):
                    self._conn.execute(
                        "UPDATE learned_rules SET last_fired_ms = ? WHERE rule_id = ?",
                        (ts, rule.rule_id),
                    )
                    self._last_applied_rule_by_source[source_channel] = rule.rule_id
                    self._conn.commit()
                    return self.get_rule(rule.rule_id)
        return None

    def explain_why(self, source_channel: str) -> str:
        """Объяснить владельцу происхождение последнего проактивного предложения или правила (/why)."""
        with self._lock:
            rid = self._last_applied_rule_by_source.get(source_channel)
            if not rid:
                row = self._conn.execute(
                    "SELECT * FROM learned_rules WHERE last_fired_ms > 0 ORDER BY last_fired_ms DESC LIMIT 1"
                ).fetchone()
            else:
                row = self._conn.execute("SELECT * FROM learned_rules WHERE rule_id = ?", (rid,)).fetchone()
            if not row:
                return "Сейчас не применялось ни одного авто-выученного правила — действовала только по твоей текущей реплике."
            rule = self._row_to_rule(row)
            return (
                f"Правило `{rule.rule_id}` ({rule.goal_key}): {rule.because_summary} "
                f"Проверка в теневом режиме: {rule.shadow_hits}/{rule.shadow_trials} совпадений, откатов: {rule.undo_count}. "
                f"Чтобы отключить навсегда — скажи «Больше так не делай»."
            )

    def revoke_last_rule(self, source_channel: str) -> str:
        """Мгновенно и навсегда убить последнее применённое правило (включая защиту от повторного обучения)."""
        with self._lock:
            rid = self._last_applied_rule_by_source.pop(source_channel, None)
            if not rid:
                row = self._conn.execute(
                    "SELECT rule_id, goal_key FROM learned_rules WHERE status = 'active' ORDER BY last_fired_ms DESC LIMIT 1"
                ).fetchone()
                if not row:
                    return "Нет активного авто-правила для отключения."
                rid = row["rule_id"]
            self._conn.execute(
                "UPDATE learned_rules SET status = 'revoked', revoked_by_owner = 1 WHERE rule_id = ?",
                (rid,),
            )
            self._conn.commit()
            return f"Поняла, правило `{rid}` отключено навсегда и больше не выучится повторно."

    def get_rule(self, rule_id: str) -> Optional[LearnedRule]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM learned_rules WHERE rule_id = ?", (rule_id,)).fetchone()
            return self._row_to_rule(row) if row else None

    @staticmethod
    def _row_to_rule(row: sqlite3.Row) -> LearnedRule:
        return LearnedRule(
            rule_id=row["rule_id"],
            situation_fp=row["situation_fp"],
            goal_key=row["goal_key"],
            status=row["status"],
            because_summary=row["because_summary"],
            skill_markdown=row["skill_markdown"],
            provenance_episodes=tuple(json.loads(row["provenance_json"] or "[]")),
            shadow_trials=int(row["shadow_trials"]),
            shadow_hits=int(row["shadow_hits"]),
            undo_count=int(row["undo_count"]),
            ignore_streak=int(row["ignore_streak"]),
            cooldown_s=int(row["cooldown_s"]),
            last_fired_ms=int(row["last_fired_ms"]),
            revoked_by_owner=bool(row["revoked_by_owner"]),
            created_at_ms=int(row["created_at_ms"]),
        )
