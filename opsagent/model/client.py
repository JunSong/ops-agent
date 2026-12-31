"""模型统一接口。Runtime 只依赖这里的类型，切换模型不需要改业务代码。

对应课程：第 04 课（角色消息）、第 23 课（模型适配器）。
"""

from dataclasses import dataclass
from typing import Literal, Protocol

RETRYABLE = frozenset({"RATE_LIMIT", "TIMEOUT", "CONNECTION", "PROVIDER_ERROR"})


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None
    output_tokens: int | None


@dataclass(frozen=True)
class ModelResponse:
    text: str
    model: str
    usage: Usage


class ModelError(Exception):
    def __init__(self, code: str, retry_after: float | None = None):
        self.code = code
        self.retry_after = retry_after  # 服务端要求的等待秒数，没有则为 None
        super().__init__(code)

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE


class ModelClient(Protocol):
    model: str

    def generate(self, messages: list[Message], timeout: float) -> ModelResponse: ...


def estimate_tokens(text: str) -> int:
    """粗略估算：中文约 1 字 1 Token，其余约 4 字符 1 Token（第 03 课）。"""
    wide = sum(1 for c in text if ord(c) > 0x2E7F)
    return wide + (len(text) - wide) // 4 + 1
