"""预算、有限重试与循环检测：保证任务一定会停下来。

对应课程：第 20 课；第 44 课（并发下的共享预算需要加锁）。
"""

import random
import threading
import time
from collections.abc import Callable
from decimal import Decimal

from opsagent.config import Limits
from opsagent.domain import BudgetExceeded, TransientError


class Budget:
    def __init__(self, limits: Limits):
        self.limits = limits
        self.tokens = 0
        self.tool_calls = 0
        self.cost = Decimal("0")
        self._started = time.monotonic()
        self._lock = threading.Lock()

    def snapshot(self) -> dict:
        """随检查点保存，恢复执行后预算继续累计，而不是重新计算。"""
        return {
            "tokens": self.tokens, "tool_calls": self.tool_calls, "cost": str(self.cost),
            "elapsed": round(time.monotonic() - self._started, 2),
        }

    def restore(self, saved: dict) -> None:
        self.tokens, self.tool_calls = saved["tokens"], saved["tool_calls"]
        self.cost = Decimal(saved["cost"])
        self._started = time.monotonic() - saved["elapsed"]

    def remaining_time(self) -> float:
        return self.limits.timeout_seconds - (time.monotonic() - self._started)

    def check(self) -> None:
        if self.remaining_time() <= 0:
            raise BudgetExceeded("TIME_LIMIT")
        if self.tokens >= self.limits.max_tokens:
            raise BudgetExceeded("TOKEN_LIMIT")
        if self.cost >= self.limits.max_cost:
            raise BudgetExceeded("COST_LIMIT")

    def add_model_usage(self, tokens: int, cost: Decimal) -> None:
        with self._lock:
            self.tokens += tokens
            self.cost += cost

    def reserve_tool_call(self) -> bool:
        """执行前先占用名额；名额用完返回 False，由调用方结束取证。"""
        with self._lock:
            if self.tool_calls >= self.limits.max_tool_calls:
                return False
            self.tool_calls += 1
            return True


def execute_with_retry(
    call: Callable, budget: Budget, *, max_retries: int = 2,
    base_delay: float = 0.05, max_delay: float = 1.0, retry_safe: bool = False,
):
    for attempt in range(max_retries + 1):
        budget.check()
        try:
            return call()
        except TransientError:
            if not retry_safe or attempt >= max_retries:
                raise
            delay = random.uniform(0, min(max_delay, base_delay * 2 ** attempt))
            if delay >= budget.remaining_time():
                raise BudgetExceeded("TIME_LIMIT") from None
            time.sleep(delay)


class LoopGuard:
    def __init__(self, max_repeat: int = 3):
        self.max_repeat = max_repeat
        self._last = None
        self._count = 0

    def observe(self, signature: str) -> None:
        self._count = self._count + 1 if signature == self._last else 1
        self._last = signature
        if self._count >= self.max_repeat:
            raise BudgetExceeded("LOOP_DETECTED")
