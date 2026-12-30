"""应用服务层：装配各模块，并提供 API、CLI、评测共用的用例入口。

对应课程：第 22 课（工程结构）、第 71 课（架构分层，接口层不承载业务规则）。
"""

from opsagent.config import Settings
from opsagent.db import Database
from opsagent.domain import Identity
from opsagent.model.gateway import ModelGateway, create_client
from opsagent.model.prompts import DEFAULT_PROMPT
from opsagent.observability.trace import Tracer
from opsagent.release.manager import ReleaseManager
from opsagent.release.manifest import build_manifest
from opsagent.runtime import followup
from opsagent.runtime.budget import Budget
from opsagent.runtime.engine import Engine
from opsagent.runtime.state import State
from opsagent.security import policy
from opsagent.security.audit import AuditLog
from opsagent.security.auth import UserDirectory
from opsagent.security.redact import redact
from opsagent.seeds.build import build_ops_db
from opsagent.store.tasks import Conflict, TaskStore
from opsagent.tools.gateway import ToolGateway
from opsagent.tools.ops_data import OpsData

MAX_FOLLOWUPS = 20
ANSWERABLE = {State.PENDING_REVIEW, State.APPROVED, State.REJECTED}


class OpsAgent:
    def __init__(
        self, settings: Settings, *, data: OpsData | None = None, client_factory=None,
        prompt: str = DEFAULT_PROMPT,
    ):
        """data 与 client_factory 可替换，评测用它注入故障和对抗行为。

        prompt 只在首次部署时生效；之后的提示词变更必须走候选发布流程。
        """
        self.settings = settings
        self.db = Database(settings.agent_db)
        if not settings.ops_db.exists():
            build_ops_db(settings.ops_db)
        self.users = UserDirectory(self.db)
        if settings.demo_mode:
            self.users.seed_demo()
        self.audit = AuditLog(self.db)
        self.tracer = Tracer(self.db)
        self.store = TaskStore(self.db)
        self.tools = ToolGateway(data or OpsData(settings.ops_db), self.audit, self.tracer)
        self.releases = ReleaseManager(self.db)
        self.releases.deploy(self.build_manifest(prompt))
        self._client_factory = client_factory or (lambda model: create_client(settings, model))
        self._clients: dict = {}
        self.engine = Engine(
            db=self.db, settings=settings, store=self.store, users=self.users,
            tools=self.tools, tracer=self.tracer, runtime_of=self._runtime_of,
        )

    def build_manifest(self, prompt: str = DEFAULT_PROMPT, model: str | None = None) -> dict:
        return build_manifest(
            self.settings, self.tools, prompt=prompt, model=model or self.settings.model
        )

    def _runtime_of(self, release_id: str):
        manifest = self.releases.manifest(release_id)
        model = manifest["model"]
        if model not in self._clients:
            self._clients[model] = self._client_factory(model)
        return self._clients[model], manifest["prompt"]

    # ---- 工单与任务 ----

    def services(self, identity: Identity) -> list[dict]:
        policy.require(identity, "task:read")
        profiles = (
            self.tools.data.service_profile(identity.tenant, s) for s in sorted(identity.services)
        )
        return [p for p in profiles if p]

    def submit(
        self, identity: Identity, *, service: str, ticket_id: str, description: str,
        request_key: str,
    ) -> dict:
        policy.require(identity, "task:create")
        if service not in identity.services:
            self.audit.record(
                tenant=identity.tenant, actor=identity.user_id, trace="-",
                action="task.create", resource=service[:64], outcome="denied",
                detail="SERVICE_FORBIDDEN",
            )
            raise PermissionError("FORBIDDEN: service")
        return self.store.create(
            identity, service=service, ticket_id=ticket_id, description=redact(description),
            request_key=request_key, release_id=self.releases.route(identity.tenant),
        )

    def get_task(self, identity: Identity, task_id: str) -> dict:
        """不存在、跨租户、无服务权限统一返回“不存在”，避免泄露任务是否存在。"""
        policy.require(identity, "task:read")
        task = self.store.get(identity.tenant, task_id)
        if task["service"] not in identity.services:
            raise LookupError("TASK_NOT_FOUND")
        return task

    def list_tasks(self, identity: Identity) -> list[dict]:
        policy.require(identity, "task:read")
        return self.store.list_tasks(identity.tenant, identity.services)

    def cancel(self, identity: Identity, task_id: str) -> dict:
        policy.require(identity, "task:create")
        return self.store.cancel(identity, task_id)

    def review(self, identity: Identity, task_id: str, **decision) -> dict:
        policy.require(identity, "report:review")
        return self.store.review(identity, task_id, **decision)

    def send_message(self, identity: Identity, task_id: str, text: str) -> dict:
        """同一个入口：等待补充信息时视为补充，已有报告时视为追问。"""
        task = self.get_task(identity, task_id)
        text = redact(text)
        state = State(task["state"])
        if state is State.NEEDS_INFO:
            policy.require(identity, "task:create")
            return self.store.supplement(identity, task_id, text)
        if state not in ANSWERABLE:
            raise Conflict("当前状态不接受追问或补充")
        history = self.store.messages(task_id)
        if len(history) >= MAX_FOLLOWUPS * 2:
            raise Conflict("本任务的追问次数已达上限")
        client, prompt = self._runtime_of(task["release_id"])
        reply, refs = followup.answer(
            task, text, history, prompt=prompt, budget=Budget(self.settings.limits),
            models=ModelGateway(client, self.db, self.tracer, self.settings),
        )
        self.store.add_turn(task_id, text, reply, refs)
        return self.store.get(identity.tenant, task_id)

    def detail(self, identity: Identity, task_id: str) -> dict:
        task = self.get_task(identity, task_id)
        checkpoint = task.pop("checkpoint")
        task.pop("claim_token")
        return {
            **task,
            "steps": checkpoint.get("steps", []),
            "evidence": checkpoint.get("evidence", []),
            "history": self.store.history(task_id),
            "messages": self.store.messages(task_id),
            "can_review": (
                task["state"] == State.PENDING_REVIEW.value
                and policy.can(identity, "report:review")
                and task["owner"] != identity.user_id
            ),
            "is_owner": task["owner"] == identity.user_id,
        }

    # ---- Worker ----

    def run_once(self) -> dict | None:
        """领取并处理一个任务；没有任务时返回 None。"""
        task = self.store.claim()
        if task is None:
            return None
        result = self.engine.process(task)
        self.releases.observe()
        return result or task
