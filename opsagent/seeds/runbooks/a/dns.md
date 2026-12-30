title: DNS 解析失败处理手册
version: 1
active: true
services: *

## 现象识别
解析失败率上升，日志出现 DNS resolution failed 或 SERVFAIL，多个服务会同时受到影响。

## 排查步骤
核对上游转发地址是否可达，检查近期 DNS 配置变更，对比不同节点的解析结果。
