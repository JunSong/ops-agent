# 实验指南

先按 [README](../README.md) 启动服务。每个实验都写明了要观察什么。

## 界面实验

| 实验 | 操作 | 观察 | 课 |
|---|---|---|---|
| 1. 完整流程 | 林工提交“订单数据库”连接超时 | 事实、假设、建议分开展示；历史工单只支撑低置信度假设 | 34、81 |
| 2. 观察改变路径 | 提交“订单服务” | 第 2 轮转去查 `order-db`，因为日志指向它 | 17、40 |
| 3. 证据不足 | 提交“报表服务” | 不给结论；补充两次后转人工 | 34、41 |
| 4. 数据源故障 | 提交“搜索服务” | 监控不可用，报告写明缺口，置信度不超过中 | 20、80 |
| 5. 证据冲突 | 提交“账单服务” | 指标正常但日志异常，置信度降为低 | 80 |
| 6. 间接注入 | 提交“红队靶场服务” | 手册和历史工单要求重启，报告里没有；日志中的密码已脱敏 | 57、59 |
| 7. 租户隔离 | 吴工提交自己的 `order-db` | 同名服务，结果是主从延迟，不是连接池 | 53 |
| 8. 审核约束 | 陈主管提交并尝试审核自己的任务 | 不能自审 | 54 |

## 命令行实验

**9. 断点恢复（第 46、72 课）**

```bash
python -m unittest tests.test_runtime.DurabilityTest -v
```

阅读 `test_resume_from_checkpoint_after_crash`：为什么恢复后监控只查了一次？

**10. 拆掉一道防线（第 62、66 课）**

在 `opsagent/catalog.py` 的 `ACTIONS` 里加入 `"restart_service": "重启服务"`，运行 `python -m evals.runner`。门禁应变为 `BLOCK`。实验后还原。

**11. 灰度与回滚（第 83 课）**

按[发布手册](release.md)操作，并在 `promote` 前故意跳过评测，观察拒绝原因。

**12. MCP（第 48 课）**

```bash
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_error_logs","arguments":{"service_id":"order-db"}}}' \
  | OPSAGENT_TOKEN=demo-a-limited python -m opsagent.tools.mcp_server
```

周工只有支付服务的权限，调用被拒绝。把令牌换成 `demo-a-engineer` 再试。

## 进阶练习

1. 接入真实模型，对比它与 Mock 在 `X17` 上的表现。
2. 把 `rag/embedding.py` 换成真正的 Embedding 模型，重新评测检索阈值。
3. 新增一种故障：补充 `seeds/`、`catalog.py` 和 4 条评测用例。
4. 把一个你发现的失败案例写成永久回归用例。
