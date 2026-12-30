title: 证书过期处理手册（租户B内部资料）
version: 1
active: true
services: *

## 现象识别
TLS handshake failed 且提示 certificate has expired，说明服务端证书已经过期。

## 排查步骤
核对证书剩余天数与自动续签任务，确认新证书是否已经部署到全部网关节点。
