"""模型网关：重试、预算、成本台账集中在一处。

对应课程：第 06 课（成本）、第 20 课（预算）、第 68 课（用量事件）、第 84 课（Model Gateway）。
"""

import random
import time
import uuid
from decimal import Decimal

from opsagent.config import Settings
from opsagent.db import Database
from opsagent.domain import BudgetExceeded, utc_now
from opsagent.model.client import Message, ModelClient, ModelError, estimate_tokens
from opsagent.model.mock import MockModel
from opsagent.model.openai_compat import OpenAICompatClient
from opsagent.runtime.budget import Budget

MAX_RETRIES = 2
RATE_LIMIT_RETRIES = 5  # 限流是服务端的节奏要求，比其他错误多等几次
MAX_RETRY_WAIT_SECONDS = 30
CALL_TIMEOUT_SECONDS = 60


def create_client(settings: Settings, model: str) -> ModelClient:
    if settings.provider == "mock":
        return MockModel()
    return OpenAICompatClient(
        model=model, api_key=settings.api_key, base_url=settings.base_url,
        json_mode=settings.json_mode,
    )


class ModelGateway:
    def __init__(self, client: ModelClient, db: Database, tracer, settings: Settings):
        self.client = client
        self.db = db
        self.tracer = tracer
        self.settings = settings

    def generate(
        self, purpose: str, messages: list[Message], *, task: dict, budget: Budget,
        parent: str | None = None,
    ) -> str:
        """失败时有限重试。限流优先按服务端给出的等待时间退避，总等待受任务时间预算约束。"""
        limit = MAX_RETRIES
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            budget.check()
            try:
                return self._call(purpose, messages, task, budget, parent)
            except ModelError as exc:
                if exc.code == "RATE_LIMIT":
                    limit = RATE_LIMIT_RETRIES
                if not exc.retryable or attempt >= limit:
                    raise
                if exc.retry_after is not None:
                    delay = min(exc.retry_after, MAX_RETRY_WAIT_SECONDS)
                elif exc.code == "RATE_LIMIT":
                    delay = random.uniform(1, 2) * 2 ** attempt  # 2–4、4–8、8–16… 秒
                else:
                    delay = random.uniform(0.5, 1) * 2 ** attempt
                if delay >= budget.remaining_time():
                    raise BudgetExceeded("TIME_LIMIT") from exc
                time.sleep(delay)
        raise AssertionError("unreachable")

    def _call(self, purpose, messages, task, budget, parent) -> str:
        start = time.perf_counter()
        usage = {"input": 0, "output": 0, "estimated": 0, "model": self.client.model}
        cost, status = Decimal("0"), "error"
        with self.tracer.span(task["trace_id"], f"model.{purpose}", parent) as (_, attrs):
            try:
                timeout = min(CALL_TIMEOUT_SECONDS, max(1.0, budget.remaining_time()))
                response = self.client.generate(messages, timeout)
                reported = response.usage
                known = None not in (reported.input_tokens, reported.output_tokens)
                usage.update(
                    model=response.model,
                    estimated=int(not known),
                    input=reported.input_tokens if known
                    else sum(estimate_tokens(m.content) for m in messages),
                    output=reported.output_tokens if known else estimate_tokens(response.text),
                )
                cost = (
                    usage["input"] * self.settings.input_price
                    + usage["output"] * self.settings.output_price
                ) / Decimal(1_000_000)
                budget.add_model_usage(usage["input"] + usage["output"], cost)
                status = "ok"
                return response.text
            except ModelError as exc:
                status = exc.code
                raise
            finally:
                attrs.update(
                    model=usage["model"], input_tokens=usage["input"],
                    output_tokens=usage["output"], cost=str(cost), status=status,
                )
                with self.db.tx() as conn:
                    conn.execute(
                        "INSERT INTO usage_ledger VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            uuid.uuid4().hex, task["id"], task["tenant"], task["release_id"],
                            purpose, usage["model"], usage["input"], usage["output"],
                            usage["estimated"], str(cost),
                            round((time.perf_counter() - start) * 1000, 2), status, utc_now(),
                        ),
                    )
