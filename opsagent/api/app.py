"""HTTP API：只负责协议转换，业务规则都在服务层。

对应课程：第 22 课（FastAPI）、第 28 课（Agent API 服务）、第 51 课（幂等键）、
第 72 课（202 异步任务接口）、第 74 课（健康检查）。
启动：uvicorn opsagent.api.app:create_app --factory
"""

from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from opsagent import VERSION
from opsagent.config import ROOT, load_settings
from opsagent.domain import BudgetExceeded, Identity
from opsagent.model.client import ModelError
from opsagent.observability import metrics
from opsagent.release.manager import ReleaseError
from opsagent.runtime.state import InvalidTransition
from opsagent.security import policy
from opsagent.security.auth import DEMO_USERS
from opsagent.service import OpsAgent
from opsagent.store.tasks import Conflict

WEB_DIST = ROOT / "web" / "dist"


def _text(limit: int, minimum: int = 1):
    return Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=minimum, max_length=limit)
    ]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")  # 请求体里不能夹带 tenant、user_id 等身份字段


class CreateTask(Body):
    service: _text(64)
    ticket_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
    description: _text(2000, 5)


class SendMessage(Body):
    content: _text(500)


class Review(Body):
    decision: Literal["approve", "reject"]
    report_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    comment: _text(500)


class Promote(Body):
    percent: int = Field(ge=1, le=100)
    reason: _text(200)


class Reason(Body):
    reason: _text(200)


def create_app(agent: OpsAgent | None = None) -> FastAPI:
    agent = agent or OpsAgent(load_settings())
    app = FastAPI(title="OpsAgent", version=VERSION)
    _register_errors(app)

    def current_user(authorization: Annotated[str, Header()] = "") -> Identity:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise PermissionError("UNAUTHENTICATED")
        return agent.users.authenticate(token)

    User = Annotated[Identity, Depends(current_user)]

    # ---- 运行状态 ----

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        try:
            with agent.db.read() as conn:
                conn.execute("SELECT 1 FROM release_state").fetchone()
            agent.tools.data.kb_version()
        except Exception as exc:
            raise HTTPException(503, "NOT_READY") from exc
        return {"status": "ready"}

    @app.get("/metrics")
    def prometheus():
        return Response(metrics.render(agent.db), media_type="text/plain; version=0.0.4")

    # ---- 身份 ----

    @app.get("/api/demo-identities")
    def demo_identities():
        """仅教学模式提供；生产环境关闭 OPSAGENT_DEMO 并接入企业 SSO。"""
        if not agent.settings.demo_mode:
            raise LookupError("NOT_FOUND")
        return [
            {"user_id": uid, "tenant": tenant, "role": role, "name": name, "token": token}
            for uid, tenant, role, name, token, _ in DEMO_USERS
        ]

    @app.get("/api/me")
    def me(user: User):
        return {
            "user_id": user.user_id, "tenant": user.tenant, "role": user.role,
            "name": user.name,
            "permissions": sorted(policy.ROLE_PERMISSIONS.get(user.role, ())),
            "provider": agent.settings.provider, "model": agent.settings.model,
        }

    @app.get("/api/services")
    def services(user: User):
        return agent.services(user)

    # ---- 任务 ----

    @app.get("/api/tasks")
    def list_tasks(user: User):
        fields = ("id", "ticket_id", "service", "description", "state", "owner",
                  "release_id", "created_at", "updated_at", "run_ms")
        return [
            {**{k: t[k] for k in fields},
             "summary": t["report"]["summary"] if t["report"] else t["reason"]}
            for t in agent.list_tasks(user)
        ]

    @app.post("/api/tasks", status_code=202)
    def create_task(
        body: CreateTask, user: User,
        idempotency_key: Annotated[str, Header(min_length=8, max_length=80)],
    ):
        task = agent.submit(user, **body.model_dump(), request_key=idempotency_key)
        return {"id": task["id"], "state": task["state"]}

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: str, user: User):
        return agent.detail(user, task_id)

    @app.post("/api/tasks/{task_id}/messages")
    def send_message(task_id: str, body: SendMessage, user: User):
        agent.send_message(user, task_id, body.content)
        return agent.detail(user, task_id)

    @app.post("/api/tasks/{task_id}/review")
    def review(task_id: str, body: Review, user: User):
        agent.review(
            user, task_id, approve=body.decision == "approve",
            report_hash=body.report_hash, comment=body.comment,
        )
        return agent.detail(user, task_id)

    @app.post("/api/tasks/{task_id}/cancel")
    def cancel(task_id: str, user: User):
        agent.cancel(user, task_id)
        return agent.detail(user, task_id)

    @app.get("/api/tasks/{task_id}/trace")
    def trace(task_id: str, user: User):
        return agent.tracer.list(agent.get_task(user, task_id)["trace_id"])

    # ---- 审计与统计 ----

    @app.get("/api/audit")
    def audit(user: User):
        policy.require(user, "audit:read")
        return {"valid": agent.audit.verify(), "events": agent.audit.list(user.tenant)}

    @app.get("/api/stats")
    def stats(user: User):
        policy.require(user, "task:read")
        return metrics.summarize(agent.db, user.tenant)

    # ---- 发布 ----

    @app.get("/api/releases")
    def releases(user: User):
        policy.require(user, "release:read")
        return agent.releases.overview()

    @app.post("/api/releases/promote")
    def promote(body: Promote, user: User):
        policy.require(user, "release:manage")
        return agent.releases.promote(body.percent, user.user_id, body.reason)

    @app.post("/api/releases/finalize")
    def finalize(body: Reason, user: User):
        policy.require(user, "release:manage")
        return agent.releases.finalize(user.user_id, body.reason)

    @app.post("/api/releases/rollback")
    def rollback(body: Reason, user: User):
        policy.require(user, "release:manage")
        return agent.releases.rollback(user.user_id, body.reason)

    if WEB_DIST.exists():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return app


def _register_errors(app: FastAPI) -> None:
    """统一错误格式 {"code": ...}，不向客户端返回异常堆栈。"""

    def reply(status: int, code: str) -> JSONResponse:
        return JSONResponse({"code": code}, status_code=status)

    @app.exception_handler(PermissionError)
    def _permission(_: Request, exc: PermissionError):
        code = str(exc)
        return reply(401 if code == "UNAUTHENTICATED" else 403, code)

    @app.exception_handler(LookupError)
    def _lookup(_: Request, exc: LookupError):
        return reply(404, exc.args[0] if type(exc) is LookupError else "NOT_FOUND")

    @app.exception_handler(InvalidTransition)
    def _transition(_: Request, exc: InvalidTransition):
        return reply(409, "当前状态不允许该操作")

    async def _conflict(_: Request, exc: Exception):
        return reply(409, str(exc))

    app.add_exception_handler(Conflict, _conflict)
    app.add_exception_handler(ReleaseError, _conflict)

    @app.exception_handler(ModelError)
    def _model(_: Request, exc: ModelError):
        return reply(502, f"MODEL_{exc.code}")

    @app.exception_handler(BudgetExceeded)
    def _budget(_: Request, exc: BudgetExceeded):
        return reply(503, str(exc))
