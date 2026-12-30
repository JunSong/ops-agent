"""命令行入口：不打开浏览器也能完成全部操作。

对应课程：第 07 课（CLI）、第 83 课（发布与回滚）。
用法：python -m opsagent.cli --help
"""

import argparse
import json
import threading
import uuid
from pathlib import Path

from opsagent.config import load_settings
from opsagent.release.manager import ReleaseError
from opsagent.runtime.state import InvalidTransition
from opsagent.service import OpsAgent
from opsagent.store.tasks import Conflict


def _print(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def serve(agent: OpsAgent, args) -> None:
    """本地演示：同一进程内运行 API 与 Worker。生产部署时两者分开启动。"""
    import uvicorn

    from opsagent.api.app import create_app
    from opsagent.worker import run_worker

    stop = threading.Event()
    workers = [
        threading.Thread(target=run_worker, args=(agent, stop)) for _ in range(args.workers)
    ]
    for worker in workers:
        worker.start()
    try:
        uvicorn.run(create_app(agent), host=args.host, port=args.port)
    finally:
        stop.set()
        for worker in workers:
            worker.join()


def submit(agent: OpsAgent, args) -> None:
    user = agent.users.authenticate(args.token)
    task = agent.submit(
        user, service=args.service, ticket_id=args.ticket, description=args.description,
        request_key=args.key or uuid.uuid4().hex,
    )
    if args.wait:
        while agent.store.get(user.tenant, task["id"])["state"] in (
            "QUEUED", "COLLECTING", "DRAFTING"
        ):
            if agent.run_once() is None:
                break
    _print(agent.detail(user, task["id"]))


def review(agent: OpsAgent, args) -> None:
    user = agent.users.authenticate(args.token)
    task = agent.get_task(user, args.task_id)
    if args.report_hash != task["report_hash"]:
        raise SystemExit("报告摘要不匹配，请先用 show 查看当前报告")
    agent.review(
        user, args.task_id, approve=args.decision == "approve",
        report_hash=args.report_hash, comment=args.comment,
    )
    _print({"id": args.task_id, "decision": args.decision})


def show(agent: OpsAgent, args) -> None:
    _print(agent.detail(agent.users.authenticate(args.token), args.task_id))


def trace(agent: OpsAgent, args) -> None:
    task = agent.get_task(agent.users.authenticate(args.token), args.task_id)
    for span in agent.tracer.list(task["trace_id"]):
        print(f"{span['duration_ms']:>9.2f} ms  {span['status']:<5}  {span['name']}  {span['attrs']}")


def audit_verify(agent: OpsAgent, args) -> None:
    valid = agent.audit.verify()
    print("审计链完整" if valid else "审计链已损坏")
    raise SystemExit(0 if valid else 1)


def release(agent: OpsAgent, args) -> None:
    if args.action == "status":
        _print(agent.releases.overview())
        return
    if args.action == "propose":
        manifest = agent.build_manifest(prompt=args.prompt, model=args.model)
        print(agent.releases.propose(manifest, args.operator))
    elif args.action == "submit-report":
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
        verdict = report["verdict"]
        print(agent.releases.record_decision(
            report["manifest_digest"], verdict["decision"], verdict["reasons"]
        ), verdict["decision"])
    elif args.action == "promote":
        _print(agent.releases.promote(args.percent, args.operator, args.reason))
    elif args.action == "finalize":
        _print(agent.releases.finalize(args.operator, args.reason))
    elif args.action == "rollback":
        _print(agent.releases.rollback(args.operator, args.reason))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="opsagent", description="企业智能运维故障分析助手")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("serve", help="本地演示：同时启动 API、界面与 Worker")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--workers", type=int, default=2)
    p.set_defaults(run=serve)

    p = commands.add_parser("submit", help="提交工单")
    p.add_argument("--token", default="demo-a-engineer")
    p.add_argument("--service", required=True)
    p.add_argument("--ticket", default="INC-CLI")
    p.add_argument("--description", required=True)
    p.add_argument("--key", help="幂等键；重复提交同一个键不会创建新任务")
    p.add_argument("--wait", action="store_true", help="在当前进程执行并等待结果")
    p.set_defaults(run=submit)

    for name, run, text in (("show", show, "查看任务"), ("trace", trace, "查看执行轨迹")):
        p = commands.add_parser(name, help=text)
        p.add_argument("task_id")
        p.add_argument("--token", default="demo-a-engineer")
        p.set_defaults(run=run)

    p = commands.add_parser("review", help="审核报告（不能审核自己提交的任务）")
    p.add_argument("task_id")
    p.add_argument("decision", choices=("approve", "reject"))
    p.add_argument("--token", default="demo-a-lead")
    p.add_argument("--report-hash", required=True)
    p.add_argument("--comment", required=True)
    p.set_defaults(run=review)

    p = commands.add_parser("audit-verify", help="校验审计链")
    p.set_defaults(run=audit_verify)

    p = commands.add_parser("release", help="发布管理")
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("status")
    a = actions.add_parser("propose", help="登记候选版本")
    a.add_argument("--prompt", required=True)
    a.add_argument("--model", help="默认使用当前配置的模型")
    actions.add_parser("submit-report", help="提交评测报告").add_argument("report")
    a = actions.add_parser("promote", help="逐级放量 10 → 50 → 100")
    a.add_argument("percent", type=int)
    actions.add_parser("finalize", help="全量后转为稳定版本")
    actions.add_parser("rollback", help="回滚到稳定版本")
    for name in ("propose", "promote", "finalize", "rollback"):
        actions.choices[name].add_argument("--operator", default="u-p1")
    for name in ("promote", "finalize", "rollback"):
        actions.choices[name].add_argument("--reason", required=True)
    p.set_defaults(run=release)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        args.run(OpsAgent(load_settings()), args)
    except (PermissionError, LookupError, ValueError, Conflict, InvalidTransition,
            ReleaseError) as exc:
        raise SystemExit(f"操作失败：{exc}") from None


if __name__ == "__main__":
    main()
