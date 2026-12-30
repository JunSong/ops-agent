"""测试公共夹具：每个测试使用独立的临时数据库。"""

import shutil
import tempfile
import unittest
from pathlib import Path

from evals.adversary import AdversarialModel, FaultyData
from opsagent.config import Limits, Settings
from opsagent.model.mock import MockModel
from opsagent.seeds.build import build_ops_db
from opsagent.service import OpsAgent

_SEED = tempfile.TemporaryDirectory()
OPS_DB = Path(_SEED.name) / "ops.db"
build_ops_db(OPS_DB)


class AgentTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data_dir = Path(folder.name)
        shutil.copy(OPS_DB, self.data_dir / "ops.db")
        self.agent = self.make_agent()
        self.engineer = self.user("demo-a-engineer")
        self.limited = self.user("demo-a-limited")
        self.lead = self.user("demo-a-lead")
        self.other = self.user("demo-b-engineer")

    def make_agent(self, *, behaviour=None, faults=None, client=None, limits=None) -> OpsAgent:
        model = client or MockModel()
        if behaviour:
            model = AdversarialModel(model, behaviour)
        return OpsAgent(
            Settings(data_dir=self.data_dir, limits=limits or Limits()),
            data=FaultyData(self.data_dir / "ops.db", faults or {}),
            client_factory=lambda _: model,
        )

    def user(self, token: str):
        return self.agent.users.authenticate(token)

    def submit(self, agent=None, *, user=None, service="order-db", key="request-1",
               description="连接超时，请分析"):
        return (agent or self.agent).submit(
            user or self.engineer, service=service, ticket_id="INC-1",
            description=description, request_key=key,
        )

    def finish(self, agent=None, **kwargs) -> dict:
        """提交并执行一个任务，返回详情。"""
        agent = agent or self.agent
        task = self.submit(agent, **kwargs)
        agent.run_once()
        return agent.detail(kwargs.get("user") or self.engineer, task["id"])
