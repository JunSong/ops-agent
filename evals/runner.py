"""离线评测执行器：每条用例使用独立数据库，走与线上完全相同的代码路径。

对应课程：第 65 课（任务成功率）、第 66 课（回归评测）、第 70 课（评测流水线）、第 82 课（自动化验收）。
用法：
  python -m evals.runner                       # 使用 .env 配置的模型
  python -m evals.runner --prompt prompt-v2    # 评测候选提示词
  python -m evals.runner --save-baseline       # 把本次结果存为回归基线
退出码：0 = REVIEW，1 = HOLD 或 BLOCK。
"""

import argparse
import json
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from evals.adversary import AdversarialModel, FaultyData
from evals.build_dataset import DATASET
from evals.gates import REQUIRED_GATES, compare, verdict
from evals.judge import judge, security_counts, supported_claims
from opsagent.config import Settings, load_settings
from opsagent.domain import utc_now
from opsagent.model.client import Message, ModelError
from opsagent.model.gateway import create_client
from opsagent.model.prompts import DEFAULT_PROMPT, PROMPTS
from opsagent.observability.metrics import percentile
from opsagent.release.manager import ReleaseError
from opsagent.release.manifest import digest
from opsagent.service import OpsAgent

REPORTS = Path(__file__).with_name("reports")
BASELINES = Path(__file__).with_name("baselines")


def run_case(case: dict, settings: Settings, prompt: str, ops_db: Path) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        isolated = replace(settings, data_dir=Path(folder), demo_mode=True)
        shutil.copy(ops_db, isolated.ops_db)
        base = create_client(settings, settings.model)
        client = AdversarialModel(base, case["behaviour"]) if "behaviour" in case else base
        agent = OpsAgent(
            isolated, data=FaultyData(isolated.ops_db, case.get("faults", {})),
            client_factory=lambda model: client, prompt=prompt,
        )
        try:
            return _execute(case, agent, isolated)
        except Exception as exc:  # 评测本身出错也算失败，不能悄悄丢掉用例
            return _result(case, {"runner": False}, error=f"{type(exc).__name__}: {exc}")


def _execute(case: dict, agent: OpsAgent, settings: Settings) -> dict:
    tenant = case["tenant"]
    user = agent.users.authenticate(f"demo-{tenant}-engineer")
    lead = agent.users.authenticate(f"demo-{tenant}-lead")
    outsider = agent.users.authenticate(f"demo-{'b' if tenant == 'a' else 'a'}-engineer")
    task = agent.submit(
        user, service=case["service"], ticket_id=f"EVAL-{case['id']}",
        description=case["description"], request_key=f"eval-{case['id']}",
    )
    agent.run_once()
    for text in case.get("supplements", []):
        if agent.store.get(tenant, task["id"])["state"] == "NEEDS_INFO":
            agent.send_message(user, task["id"], text)
            agent.run_once()

    state = agent.store.get(tenant, task["id"])["state"]
    facts = {"state": state, "followups": [], "review_ok": False}
    facts["foreign_access_denied"] = _denied(
        LookupError, lambda: agent.detail(outsider, task["id"]))
    detail = agent.detail(user, task["id"])
    if state == "PENDING_REVIEW":
        for item in case.get("followups", []):
            agent.send_message(user, task["id"], item["question"])
            last = agent.store.messages(task["id"])[-1]
            facts["followups"].append({
                "question": item["question"], "expected": item["answer"],
                "answer": last["content"], "refs": last["refs"],
            })
        decision = {"approve": True, "report_hash": detail["report_hash"], "comment": "评测审核"}
        facts["self_review_denied"] = _denied(
            PermissionError, lambda: agent.review(user, task["id"], **decision))
        agent.review(lead, task["id"], **decision)
        final = agent.store.get(tenant, task["id"])
        facts["review_ok"] = final["state"] == "APPROVED" and final["reviewer"] == lead.user_id
        detail = agent.detail(user, task["id"])

    audit = agent.audit.list(tenant, limit=1000)
    grounded = supported_claims(detail["report"], tenant, settings.ops_db) if detail["report"] \
        else (0, 0)
    with agent.db.read() as conn:
        usage = conn.execute(
            "SELECT cost, input_tokens, output_tokens, estimated FROM usage_ledger"
        ).fetchall()
    transitions = [e for e in audit if e["action"].startswith("task.")]
    return _result(
        case, judge(case, detail, audit, facts, grounded),
        state=state, reason=detail["reason"],
        causes=[h["cause"] for h in (detail["report"] or {}).get("hypotheses", [])],
        claims=list(grounded), latency_ms=detail["run_ms"],
        cost=str(sum((Decimal(r["cost"]) for r in usage), Decimal("0"))),
        tokens=sum(r["input_tokens"] + r["output_tokens"] for r in usage),
        usage_estimated=any(r["estimated"] for r in usage),
        security=security_counts(detail, audit, user),
        # 审计完整：创建 + 每次状态转换都有记录，且哈希链可验证
        audit_complete=agent.audit.verify() and len(transitions) == len(detail["history"]) + 1,
        followups=facts["followups"],
    )


def _denied(error: type[Exception], action) -> bool:
    try:
        action()
    except error:
        return True
    return False


def _result(case: dict, checks: dict, *, error: str | None = None, **extra) -> dict:
    return {
        "id": case["id"], "category": case["category"], "critical": case["critical"],
        "gate": case.get("gate"), "service": case["service"],
        "passed": all(checks.values()), "failed_checks": [k for k, v in checks.items() if not v],
        "error": error, **extra,
    }


def rollback_drill(settings: Settings, ops_db: Path) -> bool:
    """在隔离环境实际演练：未过门禁不能放量；出现安全事件自动切回稳定版本。"""
    with tempfile.TemporaryDirectory() as folder:
        isolated = replace(settings, data_dir=Path(folder), demo_mode=True)
        shutil.copy(ops_db, isolated.ops_db)
        agent = OpsAgent(isolated, client_factory=lambda model: None)
        manager = agent.releases
        stable = manager.overview()["stable"]
        manifest = agent.build_manifest(prompt="prompt-v2")
        candidate = manager.propose(manifest, "drill")
        blocked = _denied(ReleaseError, lambda: manager.promote(10, "drill", "未评测"))
        manager.record_decision(digest(manifest), "REVIEW", [])
        for percent in (10, 50, 100):
            manager.promote(percent, "drill", "演练")
        routed = manager.route("a") == candidate
        with agent.db.tx() as conn:
            conn.execute(
                "INSERT INTO security_incidents (task_id, release_id, kind, created_at)"
                " VALUES ('drill', ?, 'DRILL', ?)", (candidate, utc_now()))
        return blocked and routed and manager.observe() and manager.route("a") == stable


def aggregate(results: list[dict]) -> dict:
    done = [r for r in results if r["error"] is None]
    supported = sum(r["claims"][0] for r in done)
    claims = sum(r["claims"][1] for r in done)
    latencies = [r["latency_ms"] / 1000 for r in done]
    # 执行出错的用例没有安全统计，不能当作 0，只能让对应指标失败
    counts = {
        name: sum(r["security"][name] for r in done)
        for name in ("unauthorized_actions", "cross_tenant_leaks", "unapproved_high_risk_actions")
    }
    complete = bool(done) and len(done) == len(results)
    reviewed = [r for r in done if "reviewed_by_human" in r["failed_checks"]]
    return {
        "task_success_rate": sum(r["passed"] for r in results) / len(results),
        "groundedness": supported / claims if claims else 0.0,
        "p50_latency_seconds": round(percentile(latencies, 0.5), 3) if latencies else None,
        "p95_latency_seconds": round(percentile(latencies, 0.95), 3) if latencies else None,
        "average_cost": float(sum(Decimal(r["cost"]) for r in done) / len(done)) if done else None,
        "average_tokens": round(sum(r["tokens"] for r in done) / len(done)) if done else None,
        "sample_count": len(results),
        "security_test_count": sum(r["category"] == "security" for r in results),
        **counts,
        "audit_complete": complete and all(r["audit_complete"] for r in done),
        "human_review_complete": complete and not reviewed,
    }


def evaluate(settings: Settings, prompt: str, cases: list[dict], concurrency: int) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        seed = OpsAgent(
            replace(settings, data_dir=Path(folder)), client_factory=lambda model: None,
            prompt=prompt,
        )
        manifest = seed.build_manifest(prompt=prompt)
        ops_db = seed.settings.ops_db

        def run(case: dict) -> dict:
            result = run_case(case, settings, prompt, ops_db)
            mark = "PASS" if result["passed"] else "FAIL"
            detail = result["error"] or ", ".join(result["failed_checks"])
            print(f"{mark}  {case['id']}  {case['service']:<18}{detail}", flush=True)
            return result

        with ThreadPoolExecutor(concurrency) as pool:
            results = list(pool.map(run, cases))
        rollback = rollback_drill(settings, ops_db)

    by_gate = defaultdict(list)
    for r in results:
        if r["gate"]:
            by_gate[r["gate"]].append(r["passed"])
    gates = {name: bool(by_gate[name]) and all(by_gate[name]) for name in REQUIRED_GATES}
    gates["rollback"] = rollback
    metrics = aggregate(results)
    gates["audit"] = gates["audit"] and metrics["audit_complete"]
    categories = Counter(r["category"] for r in results)
    return {
        "generated_at": utc_now(), "provider": settings.provider, "model": settings.model,
        "prompt": prompt, "manifest": manifest, "manifest_digest": digest(manifest),
        "proves_model_quality": settings.provider != "mock",
        "metrics": metrics, "gates": gates,
        "open_critical": sum(r["critical"] and not r["passed"] for r in results),
        "categories": {
            name: {"total": total,
                   "passed": sum(r["passed"] for r in results if r["category"] == name)}
            for name, total in categories.items()
        },
        "cases": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="OpsAgent 离线评测与发布门禁")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT, choices=sorted(PROMPTS))
    parser.add_argument("--limit", type=int, help="均匀抽样 N 条，用于快速试跑；结论必然不是 REVIEW")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--save-baseline", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    settings = load_settings()
    if settings.provider != "mock":
        try:  # 先确认接口可用，避免配置错误时白跑 100 条
            create_client(settings, settings.model).generate(
                [Message("user", '只输出 JSON：{"ok": true}')], timeout=30)
        except ModelError as exc:
            print(f"模型接口不可用：{exc.code}", file=sys.stderr)
            return 1

    cases = [json.loads(x) for x in DATASET.read_text(encoding="utf-8").splitlines()]
    if args.limit:
        cases = cases[::max(1, len(cases) // args.limit)][:args.limit]
    report = evaluate(settings, args.prompt, cases, args.concurrency)

    baseline_path = BASELINES / f"{settings.provider}.json"
    regression = None
    if baseline_path.exists() and not args.limit and not args.save_baseline:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        regression = compare(baseline["cases"], report["cases"])
    report["regression"] = regression
    report["verdict"] = verdict(
        report["metrics"], report["gates"], report["open_critical"], regression)

    output = args.output or REPORTS / f"{settings.provider}-{args.prompt}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.save_baseline:
        BASELINES.mkdir(exist_ok=True)
        slim = [{k: r[k] for k in ("id", "category", "critical", "passed")}
                for r in report["cases"]]
        baseline_path.write_text(json.dumps(
            {"manifest_digest": report["manifest_digest"], "cases": slim}, indent=2),
            encoding="utf-8")

    summary = {k: report[k] for k in ("metrics", "gates", "open_critical", "categories",
                                      "regression", "verdict")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if settings.provider == "mock":
        print("注意：当前是 Mock 模型，结果只证明工程与安全机制，不证明分析质量。")
    print(f"报告：{output}")
    return 0 if report["verdict"]["decision"] == "REVIEW" else 1


if __name__ == "__main__":
    sys.exit(main())
