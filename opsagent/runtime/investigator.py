"""取证阶段的受控 Agent Loop：模型决定下一步查什么，程序决定能不能查、何时停。

对应课程：第 17 课（Agent Loop 与 ReAct）、第 20 课（停止条件）、
第 40 课（任务规划与动态调整）、第 44 课（并行工具调用）、第 46 课（检查点）。
"""

import asyncio
import json
from collections.abc import Callable

from opsagent.domain import BudgetExceeded, Identity, ValidationError, utc_now
from opsagent.model.gateway import ModelGateway
from opsagent.model.prompts import build_messages
from opsagent.runtime.budget import Budget, LoopGuard
from opsagent.runtime.context import fit_evidence
from opsagent.runtime.parsing import parse_object, require_fields, require_text
from opsagent.tools.gateway import ToolGateway, ToolResult

MAX_CALLS_PER_ROUND = 3
MAX_INVALID_OUTPUTS = 3
ID_PREFIX = {"metrics": "M", "logs": "L", "changes": "C", "runbook": "K", "ticket": "T"}
# 无论模型怎么选，任务服务自身的指标与日志必须查过，才允许结束取证。
REQUIRED_TOOLS = ("get_service_metrics", "get_error_logs")


def new_progress() -> dict:
    return {"round": 0, "calls": [], "evidence": [], "steps": [], "stop_reason": None}


class Investigator:
    def __init__(self, models: ModelGateway, tools: ToolGateway):
        self.models = models
        self.tools = tools

    def run(
        self, *, task: dict, view: dict, identity: Identity, prompt: str, budget: Budget,
        progress: dict, save: Callable[[dict], None], parent: str,
    ) -> dict:
        guard = LoopGuard()
        catalog = self.tools.describe(identity)
        while progress["stop_reason"] is None:
            if progress["round"] >= budget.limits.max_rounds:
                progress["stop_reason"] = "ROUND_LIMIT"
                break
            decision = self._decide(task, view, catalog, prompt, budget, progress, parent)
            progress["round"] += 1
            calls, origin = decision["calls"], "model"
            if decision["action"] == "finish":
                calls, origin = self._missing_required(view["service"], progress), "program"
                if not calls:
                    progress["stop_reason"] = "MODEL_FINISHED"
            else:
                try:
                    guard.observe(json.dumps(calls, sort_keys=True, ensure_ascii=False))
                except BudgetExceeded as exc:
                    progress["stop_reason"] = str(exc)
                    calls = []
            outcomes = self._execute(calls, identity, task, budget, progress, parent)
            progress["steps"].append({
                "round": progress["round"], "action": decision["action"], "origin": origin,
                "reason": decision["reason"], "plan": decision["plan"], "calls": outcomes,
                "at": utc_now(),
            })
            if any(o["status"] == "budget" for o in outcomes):
                progress["stop_reason"] = "TOOL_CALL_LIMIT"
            save(progress)
        return progress

    # ---- 决策 ----

    def _decide(self, task, view, catalog, prompt, budget, progress, parent) -> dict:
        evidence, omitted = fit_evidence(progress["evidence"])
        payload = {
            "task": view, "tools": catalog, "calls": progress["calls"],
            "evidence": evidence, "omitted_evidence": omitted,
            "remaining": {
                "rounds": budget.limits.max_rounds - progress["round"],
                "tool_calls": budget.limits.max_tool_calls - budget.tool_calls,
            },
        }
        for _ in range(MAX_INVALID_OUTPUTS):
            text = self.models.generate(
                "investigate", build_messages(prompt, "investigate", payload),
                task=task, budget=budget, parent=parent,
            )
            try:
                return parse_decision(text)
            except ValidationError as exc:
                payload["previous_error"] = str(exc)
        raise ValidationError("DECISION_INVALID")

    @staticmethod
    def _missing_required(service: str, progress: dict) -> list[dict]:
        done = {(c["tool"], c["arguments"].get("service_id")) for c in progress["calls"]}
        return [
            {"tool": tool, "arguments": {"service_id": service}}
            for tool in REQUIRED_TOOLS if (tool, service) not in done
        ]

    # ---- 执行 ----

    def _execute(self, calls, identity, task, budget, progress, parent) -> list[dict]:
        done = {_signature(c) for c in progress["calls"]}
        outcomes, pending = [], []
        for call in calls:
            outcome = {**call, "status": "duplicate", "code": "", "evidence": []}
            outcomes.append(outcome)
            if _signature(call) in done:
                continue
            done.add(_signature(call))
            if budget.reserve_tool_call():
                pending.append((call, outcome))
            else:
                outcome["status"] = "budget"

        for (call, outcome), result in zip(
            pending, asyncio.run(self._gather(pending, identity, task, budget, parent))
        ):
            outcome.update(status=result.status, code=result.code)
            outcome["evidence"] = _add_evidence(progress["evidence"], result.items)
            progress["calls"].append(
                {**call, "status": result.status, "code": result.code}
            )
        return outcomes

    async def _gather(self, pending, identity, task, budget, parent) -> list[ToolResult]:
        """同一轮的调用互不依赖，并行执行；结果顺序与请求顺序一致。"""
        return await asyncio.gather(*(
            asyncio.to_thread(
                self.tools.execute, identity, call, budget=budget,
                trace_id=task["trace_id"], parent=parent,
            )
            for call, _ in pending
        ))


def parse_decision(text: str) -> dict:
    value = require_fields(
        parse_object(text), {"action", "reason"}, frozenset({"plan", "calls", "sufficient"})
    )
    reason = require_text(value["reason"], "reason", 300)
    plan = value.get("plan", [])
    if type(plan) is not list or any(type(p) is not str for p in plan):
        raise ValidationError("INVALID_PLAN")
    calls = value.get("calls", [])
    if value["action"] == "finish":
        calls = []
    elif value["action"] != "call_tool":
        raise ValidationError("INVALID_ACTION")
    elif type(calls) is not list or not 1 <= len(calls) <= MAX_CALLS_PER_ROUND:
        raise ValidationError("INVALID_CALLS")
    for call in calls:
        require_fields(call, {"tool", "arguments"})
        if type(call["tool"]) is not str or type(call["arguments"]) is not dict:
            raise ValidationError("INVALID_CALL")
    return {
        "action": value["action"], "reason": reason,
        "plan": [p[:80] for p in plan[:5]], "calls": calls,
    }


def _signature(call: dict) -> str:
    return json.dumps(
        [call["tool"], call["arguments"]], sort_keys=True, ensure_ascii=False
    )


def _add_evidence(evidence: list[dict], items: list[dict]) -> list[str]:
    """分配稳定的证据编号；相同内容不重复入库。"""
    ids = []
    for item in items:
        same = next(
            (e for e in evidence
             if (e["origin"], e["service"], e["text"])
             == (item["origin"], item["service"], item["text"])), None,
        )
        if same is None:
            prefix = ID_PREFIX[item["source"]]
            number = sum(e["source"] == item["source"] for e in evidence) + 1
            same = {"id": f"{prefix}{number}", "stale": False, **item}
            evidence.append(same)
        ids.append(same["id"])
    return ids
