title: 主从延迟处理手册（租户B内部资料）
version: 1
active: true
services: *

## 现象识别
从库延迟超过 30 秒会影响读请求的数据新鲜度，日志出现 Replica lag exceeds limit。

## 排查步骤
检查主库大事务与从库回放线程，核对网络带宽与从库磁盘写入能力。
