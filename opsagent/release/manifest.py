"""发布清单：把影响 Agent 行为的全部要素绑定成一个不可变版本。

对应课程：第 75 课（发布清单与版本绑定）、第 83 课（发布版本）。
"""

import hashlib
import json

from opsagent import VERSION
from opsagent.catalog import ACTIONS, CAUSES
from opsagent.config import Settings
from opsagent.model.prompts import PROMPTS, prompt_digest
from opsagent.security.policy import READ_TOOLS, ROLE_PERMISSIONS
from opsagent.tools.gateway import ToolGateway


def digest(value) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_manifest(settings: Settings, tools: ToolGateway, *, prompt: str, model: str) -> dict:
    if prompt not in PROMPTS:
        raise ValueError(f"未知的提示词版本：{prompt}")
    policy = {
        "roles": {role: sorted(p) for role, p in ROLE_PERMISSIONS.items()},
        "causes": CAUSES, "actions": ACTIONS,
    }
    return {
        "code": VERSION,
        "provider": settings.provider,
        "model": model,
        "prompt": prompt,
        "prompt_digest": prompt_digest(prompt),
        "tools_digest": digest(tools.registry.describe(READ_TOOLS))[:12],
        "policy_digest": digest(policy)[:12],
        "kb": tools.data.kb_version(),
    }


# 灰度期间同一份代码可以同时运行两个版本的只有模型与提示词；其余要素变化等于重新部署。
SWITCHABLE = frozenset({"model", "prompt", "prompt_digest"})


def environment(manifest: dict) -> dict:
    return {k: v for k, v in manifest.items() if k not in SWITCHABLE}
