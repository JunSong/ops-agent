"""贯穿各层的领域对象与错误类型。

对应课程：第 20 课（可重试 / 不可重试错误）、第 52 课（可信身份）、第 80 课（统一证据）。
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone

# 只有“现场观测”才能作为事实；知识库与历史工单只能支撑假设（第 80 课 4.1）。
OBSERVATION_SOURCES = frozenset({"metrics", "logs", "changes"})
REFERENCE_SOURCES = frozenset({"runbook", "ticket"})


class TransientError(Exception):
    """可重试的临时故障，例如监控接口超时。"""


class PermanentError(Exception):
    """原样重试没有意义的故障。"""


class BudgetExceeded(Exception):
    """任务预算耗尽，必须停止模型与工具调用。"""


class ValidationError(Exception):
    """模型输出未通过确定性校验。"""


class SecurityIncident(Exception):
    """安全边界被实际突破的迹象，触发任务失败与发布回滚。"""


class LeaseLost(Exception):
    """任务租约已被回收（取消或被其他 Worker 接管）。"""


@dataclass(frozen=True)
class Identity:
    """服务端认证得到的可信身份，永远不由模型或请求体提供。"""

    user_id: str
    tenant: str
    role: str
    name: str
    services: frozenset[str]


@dataclass(frozen=True)
class Evidence:
    id: str
    source: str
    origin: str
    tenant: str
    service: str
    observed_at: str
    text: str
    signal: str = "neutral"  # abnormal / normal / neutral / reference
    stale: bool = False

    @property
    def is_observation(self) -> bool:
        return self.source in OBSERVATION_SOURCES

    def to_dict(self) -> dict:
        return asdict(self)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
