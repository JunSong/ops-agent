title: CPU 饱和处理手册（租户B内部资料）
version: 1
active: true
services: *

## 现象识别
CPU 使用率长期高于 85% 且接口延迟升高，日志出现 Request timeout，说明计算资源已经饱和。

## 排查步骤
采样 CPU 热点，核对是否有新增计算任务，评估实例数量是否匹配当前流量。
