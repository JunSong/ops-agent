"""工具注册表与参数 Schema 校验。

对应课程：第 11 课（Tool Calling）、第 19 课（注册与 Schema）。
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict
    handler: Callable
    cacheable: bool = False


def check_schema(schema: dict, arguments) -> None:
    """只支持本项目用到的子集：string、minLength、maxLength、required、禁止多余字段。"""
    if type(arguments) is not dict:
        raise ValueError("INVALID_ARGUMENTS")
    properties = schema["properties"]
    for key in schema["required"]:
        if key not in arguments:
            raise ValueError(f"MISSING_ARGUMENT: {key}")
    for key, value in arguments.items():
        rule = properties.get(key)
        if rule is None:
            raise ValueError(f"UNEXPECTED_ARGUMENT: {key}")
        if type(value) is not str:
            raise ValueError(f"INVALID_TYPE: {key}")
        if not rule.get("minLength", 0) <= len(value.strip()) <= rule.get("maxLength", 200):
            raise ValueError(f"INVALID_LENGTH: {key}")


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError("DUPLICATE_TOOL")
        self._tools[tool.name] = tool

    def get(self, name) -> Tool | None:
        return self._tools.get(name) if isinstance(name, str) else None

    def describe(self, allowed: frozenset[str]) -> list[dict]:
        """只把有权使用的工具告诉模型。"""
        return [
            {"name": t.name, "description": t.description, "parameters": t.parameters}
            for t in self._tools.values()
            if t.name in allowed
        ]
