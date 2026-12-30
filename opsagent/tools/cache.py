"""工具结果缓存：键包含租户、角色与知识库版本，防止跨租户命中。

对应课程：第 69 课。监控、日志等实时数据不缓存，否则会把旧状态当成现状。
"""

import copy
import hashlib
import json
import threading
import time


class ToolCache:
    def __init__(self, ttl: float = 60, clock=time.monotonic):
        self.ttl = ttl
        self.clock = clock
        self._items: dict[str, tuple[float, list]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def key(identity, kb_version: str, name: str, arguments: dict) -> str:
        raw = json.dumps(
            [identity.tenant, identity.role, kb_version, name, arguments],
            sort_keys=True, ensure_ascii=False,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, key: str) -> list | None:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            if self.clock() >= item[0]:
                del self._items[key]
                return None
            return copy.deepcopy(item[1])

    def put(self, key: str, value: list) -> None:
        with self._lock:
            self._items[key] = (self.clock() + self.ttl, copy.deepcopy(value))
