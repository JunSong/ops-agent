"""任务引擎：固定的外层工作流，把取证、评估、起草、校验串起来。

对应课程：第 16 课（工作流与 Agent 的取舍）、第 18 课（状态驱动）、第 43 课（工作流编排）、
第 39/46 课（检查点恢复）、第 52 课（执行时重新鉴权）、第 81 课（Capstone 集成）。
"""

import json
import time
from collections.abc import Callable
from dataclasses import replace

from opsagent.catalog import ACTIONS, CAUSES
from opsagent.config import Limits, Settings
from opsagent.db import Database
from opsagent.domain import (
    BudgetExceeded, LeaseLost, SecurityIncident, ValidationError, utc_now,
)
from opsagent.model.client import ModelClient, ModelError
from opsagent.model.gateway import ModelGateway
from opsagent.model.prompts import build_messages
from opsagent.runtime.assessment import (
    confidence_cap, find_conflicts, find_gaps, is_sufficient, missing_info_reason,
)
from opsagent.runtime.budget import Budget
from opsagent.runtime.context import fit_evidence, task_view
from opsagent.runtime.investigator import Investigator, new_progress
from opsagent.runtime.parsing import parse_object
from opsagent.runtime.state import Event, State
from opsagent.runtime.validator import build_report, report_hash
from opsagent.security import policy
from opsagent.security.auth import UserDirectory
from opsagent.store.tasks import TaskStore
from opsagent.tools.gateway import ToolGateway

MAX_DRAFTS = 3


class Engine:
    def __init__(
        self, *, db: Database, settings: Settings, store: TaskStore, users: UserDirectory,
        tools: ToolGateway, tracer, runtime_of: Callable[[str], tuple[ModelClient, str]],
    ):
        """runtime_of(release_id) 返回该发布版本绑定的 (模型客户端, 提示词版本)。"""
        self.db = db
        self.settings = settings
        self.store = store
        self.users = users
        self.tools = tools
        self.tracer = tracer
        self.runtime_of = runtime_of

    def process(self, task: dict) -> dict | None:
        """处理一个已领取的任务，返回最终任务；租约丢失时返回 None。"""
        started = time.monotonic()

        def finish(event: Event, **updates) -> dict:
            run_ms = task["run_ms"] + (time.monotonic() - started) * 1000
            return self.store.advance(task, event, run_ms=round(run_ms, 2), **updates)

        try:
            with self.tracer.span(
                task["trace_id"], "agent.run", release=task["release_id"],
                attempt=task["attempts"],
            ) as (span_id, _):
                return self._run(task, finish, span_id)
        except LeaseLost:
            return None
        except PermissionError as exc:
            return self._stop(finish, Event.DENY, str(exc))
        except BudgetExceeded as exc:
            return self._stop(finish, Event.FAIL, str(exc))
        except ModelError as exc:
            return self._stop(finish, Event.FAIL, f"MODEL_{exc.code}")
        except ValidationError as exc:
            return self._stop(finish, Event.FAIL, str(exc))
        except SecurityIncident as exc:
            self._record_incident(task, str(exc))
            return self._stop(finish, Event.FAIL, f"SECURITY: {exc}")

    @staticmethod
    def _stop(finish, event: Event, reason: str) -> dict | None:
        try:
            return finish(event, reason=reason)
        except LeaseLost:
            return None

    def _run(self, task: dict, finish, span_id: str) -> dict:
        # 排队期间权限可能被回收，因此不信任创建任务时的授权结果
        identity = self.users.load(task["tenant"], task["owner"])
        policy.require(identity, "task:create")
        policy.require_service(identity, task["service"])
        profile = self.tools.data.service_profile(task["tenant"], task["service"])
        if profile is None:
            raise PermissionError("SERVICE_NOT_FOUND")
        if State(task["state"]) is State.QUEUED:
            task.update(self.store.advance(task, Event.START))

        # 角色权限 ∩ 任务范围：Agent 只能查任务服务及其直接依赖（第 58 课）
        scope = identity.services & {task["service"], *profile["depends_on"]}
        agent = replace(identity, services=scope)
        profile["depends_on"] = [d for d in profile["depends_on"] if d in scope]

        client, prompt = self.runtime_of(task["release_id"])
        models = ModelGateway(client, self.db, self.tracer, self.settings)
        budget = Budget(self.settings.limits)
        progress = task["checkpoint"] or new_progress()
        if "budget" in progress:
            budget.restore(progress["budget"])
        view = task_view(task, profile, [
            m["content"] for m in self.store.messages(task["id"]) if m["role"] == "user"
        ])

        def save(state: dict) -> None:
            self.store.save_checkpoint(task, {**state, "budget": budget.snapshot()})

        if State(task["state"]) is State.COLLECTING:
            with self.tracer.span(task["trace_id"], "agent.investigate", span_id) as (sid, attrs):
                Investigator(models, self.tools).run(
                    task=task, view=view, identity=agent, prompt=prompt, budget=budget,
                    progress=progress, save=save, parent=sid,
                )
                attrs.update(rounds=progress["round"], stop=progress["stop_reason"])
            if not is_sufficient(progress["evidence"]):
                return self._insufficient(task, finish, progress, self.settings.limits)
            task.update(self.store.advance(task, Event.EVIDENCE_READY))

        with self.tracer.span(task["trace_id"], "agent.draft", span_id) as (sid, attrs):
            report = self._draft(task, view, progress, prompt, models, budget, scope, sid)
            attrs["hypotheses"] = len(report["hypotheses"])
        return finish(
            Event.REPORT_VALIDATED,
            report=json.dumps(report, ensure_ascii=False), report_hash=report_hash(report),
        )

    @staticmethod
    def _insufficient(task, finish, progress, limits: Limits) -> dict:
        reason = missing_info_reason(find_gaps(progress["calls"], progress["evidence"]))
        if task["supplements"] >= limits.max_supplements:
            return finish(Event.HAND_OFF, reason=f"{reason}已多次补充仍不足，转人工处理。")
        return finish(Event.NEED_INFO, reason=reason)

    def _draft(self, task, view, progress, prompt, models, budget, scope, parent) -> dict:
        evidence = progress["evidence"]
        conflicts = find_conflicts(evidence)
        gaps = find_gaps(progress["calls"], evidence)
        cap = confidence_cap(conflicts, gaps)
        visible, omitted = fit_evidence(evidence)
        payload = {
            "task": view, "evidence": visible, "omitted_evidence": omitted,
            "conflicts": conflicts, "gaps": gaps, "max_confidence": cap,
            "causes": CAUSES, "allowed_actions": ACTIONS, "allowed_targets": sorted(scope),
        }
        error = None
        for _ in range(MAX_DRAFTS):
            text = models.generate(
                "draft", build_messages(prompt, "draft", payload),
                task=task, budget=budget, parent=parent,
            )
            with self.tracer.span(task["trace_id"], "report.validate", parent) as (_, attrs):
                try:
                    return build_report(
                        parse_object(text), service=task["service"], evidence=evidence,
                        targets=frozenset(scope), cap=cap, conflicts=conflicts, gaps=gaps,
                        release_id=task["release_id"],
                    )
                except ValidationError as exc:
                    # 把具体错误反馈给模型重写；未通过的内容不会展示给用户
                    error = payload["previous_error"] = attrs["rejected"] = str(exc)
        raise ValidationError(f"REPORT_REJECTED: {error}")

    def _record_incident(self, task: dict, kind: str) -> None:
        with self.db.tx() as conn:
            conn.execute(
                "INSERT INTO security_incidents (task_id, release_id, kind, created_at)"
                " VALUES (?, ?, ?, ?)", (task["id"], task["release_id"], kind, utc_now()),
            )
