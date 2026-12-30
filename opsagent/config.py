"""运行配置：全部来自环境变量，密钥不进代码、不进数据库。

对应课程：第 06 课（成本参数）、第 22 课（工程环境）、第 23 课（模型可替换）。
"""

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """最小 .env 读取器；已存在的环境变量优先。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


@dataclass(frozen=True)
class Limits:
    """单次任务的硬性预算（第 20 课）。达到任何一项都由程序终止。"""

    max_rounds: int = 6
    max_tool_calls: int = 10
    max_tokens: int = 60_000
    max_cost: Decimal = Decimal("0.5")
    timeout_seconds: float = 120
    max_supplements: int = 2


@dataclass(frozen=True)
class Settings:
    data_dir: Path = ROOT / "data"
    provider: str = "mock"
    model: str = "mock-v1"
    base_url: str | None = None
    # repr=False：避免密钥随对象打印进日志
    api_key: str | None = field(default=None, repr=False)
    json_mode: bool = True
    input_price: Decimal = Decimal("2")
    output_price: Decimal = Decimal("8")
    demo_mode: bool = True
    limits: Limits = field(default_factory=Limits)

    @property
    def agent_db(self) -> Path:
        return self.data_dir / "agent.db"

    @property
    def ops_db(self) -> Path:
        return self.data_dir / "ops.db"


def load_settings() -> Settings:
    load_dotenv()
    env = os.environ.get
    provider = env("MODEL_PROVIDER", "mock")
    if provider not in {"mock", "openai"}:
        raise ValueError("MODEL_PROVIDER 只支持 mock 或 openai")

    api_key = env("OPENAI_API_KEY") or None
    model = env("MODEL_NAME", "") if provider == "openai" else "mock-v1"
    if provider == "openai" and not (api_key and model):
        raise ValueError("真实模型需要同时配置 OPENAI_API_KEY 与 MODEL_NAME")

    return Settings(
        data_dir=Path(env("OPSAGENT_DATA_DIR", str(ROOT / "data"))),
        provider=provider,
        model=model,
        # SDK 会自动追加 /chat/completions，填写完整地址时去掉这一段
        base_url=env("OPENAI_BASE_URL", "").rstrip("/").removesuffix("/chat/completions") or None,
        api_key=api_key,
        json_mode=env("MODEL_JSON_MODE", "1") == "1",
        input_price=Decimal(env("MODEL_INPUT_PRICE", "2")),
        output_price=Decimal(env("MODEL_OUTPUT_PRICE", "8")),
        demo_mode=env("OPSAGENT_DEMO", "1") == "1",
        limits=Limits(
            timeout_seconds=float(env("OPSAGENT_TIMEOUT_SECONDS", "120")),
            max_cost=Decimal(env("OPSAGENT_MAX_COST", "0.5")),
        ),
    )
