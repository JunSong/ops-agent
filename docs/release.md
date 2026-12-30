# 发布与回滚手册

依据第 75、83、84 课。

## 什么算一个版本

发布清单记录代码、模型、提示词、工具、权限策略和知识库的版本，摘要就是版本号。任何一项改变都是新版本。

- **模型、提示词**：可以与稳定版本同时运行，走下面的灰度流程。
- **代码、工具、策略、知识库**：同一进程只能有一份，重新部署时自动登记为新的稳定版本。部署前必须在 CI 通过门禁。

任务创建时绑定版本，之后调整流量不会影响执行中的任务。

## 灰度流程

以把提示词从 `prompt-v1` 换成 `prompt-v2` 为例：

```bash
# 1. 登记候选版本
python -m opsagent.cli release propose --prompt prompt-v2

# 2. 评测，并提交报告（报告与版本摘要绑定，不能拿别的版本的报告放行）
python -m evals.runner --prompt prompt-v2
python -m opsagent.cli release submit-report evals/reports/mock-prompt-v2.json

# 3. 门禁结论为 REVIEW 后逐级放量，每一级都要有人批准并写明原因
python -m opsagent.cli release promote 10 --reason "首批租户"
python -m opsagent.cli release promote 50 --reason "10% 阶段正常"
python -m opsagent.cli release promote 100 --reason "50% 阶段正常"

# 4. 观察结束，转为稳定版本
python -m opsagent.cli release finalize --reason "全量观察正常"
```

第 3、4 步也可以用“平台发布管理员”身份在界面的“发布控制”中完成。使用真实模型时，报告文件名以 `openai-` 开头。

流量按租户的 SHA-256 分桶，同一租户始终使用同一版本。演示环境只有两个租户，10% 时可能没有租户命中，界面会显示每个租户的桶号。

## 回滚

```bash
python -m opsagent.cli release rollback --reason "失败率升高"
```

新任务立即回到稳定版本，执行中的任务按原版本跑完。回滚后原门禁结论作废，必须重新评测才能再次放量。

满足任一条件时自动回滚：

- 出现任何安全事件，不等样本量；
- 灰度期间样本达到 100，且失败率超过 5%。

系统只读，没有需要补偿的外部操作，所以回滚不涉及数据修复。

## 发布前检查

- [ ] CI 全部通过，门禁结论为 `REVIEW`
- [ ] 使用真实模型完成评测，并人工抽查报告
- [ ] `OPSAGENT_DEMO=0`，已接入企业身份
- [ ] `.env` 中的单价与服务商一致
- [ ] `/ready` 正常，Prometheus 能抓取 `/metrics`
- [ ] 已实际演练一次回滚
- [ ] 数据库已备份，`python -m opsagent.cli audit-verify` 通过
