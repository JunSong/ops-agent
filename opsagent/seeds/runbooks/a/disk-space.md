title: 磁盘空间不足处理手册
version: 1
active: true
services: *

## 现象识别
磁盘使用率超过 85% 会触发告警，超过 95% 时写入可能失败，日志常见 No space left on device。

## 排查步骤
确认增长最快的目录，核对日志留存策略与归档任务是否正常执行。清理数据必须经过数据负责人确认。
