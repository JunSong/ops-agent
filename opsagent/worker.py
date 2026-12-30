"""Worker 进程：从持久化队列领取任务并执行。可以启动多个。

对应课程：第 72 课（异步 Worker）、第 74 课（API 与 Worker 分进程部署）。
用法：python -m opsagent.worker
"""

import logging
import signal
import threading

from opsagent.config import load_settings
from opsagent.service import OpsAgent

POLL_SECONDS = 0.5
logger = logging.getLogger("opsagent.worker")


def run_worker(app: OpsAgent, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            task = app.run_once()
        except Exception as exc:  # 单个任务的意外错误不能让 Worker 退出；租约到期后会重试
            logger.error("task crashed: %s", type(exc).__name__, exc_info=True)
            task = None
        if task is None:
            stop.wait(POLL_SECONDS)
        else:
            logger.info("task=%s state=%s", task["id"], task["state"])


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())  # 处理完当前任务再退出
    app = OpsAgent(load_settings())
    logger.info("worker started, provider=%s", app.settings.provider)
    run_worker(app, stop)


if __name__ == "__main__":
    main()
