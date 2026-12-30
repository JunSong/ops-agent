# 课程对照表

说明：**实现**表示代码里有对应机制；**基础**表示概念被用到，但没有单独模块；**未用**表示有意不采用，并写明原因。

## 第 1–2 周：大模型基础

| 课 | 主题 | 情况 | 位置或说明 |
|---|---|---|---|
| 01 | AI 与生成式 AI | 基础 | |
| 02 | 大模型如何生成文字 | 基础 | 输出不确定，所以必须由程序校验 |
| 03 | Token 与上下文窗口 | 实现 | `model/client.py` 的 `estimate_tokens` |
| 04 | 提示词与角色消息 | 实现 | `model/prompts.py`：规则在 system，数据在 user |
| 05 | 结构化输出 JSON | 实现 | `runtime/parsing.py` |
| 06 | 模型 API 与成本 | 实现 | `model/openai_compat.py`、`model/gateway.py` |
| 07 | LLM 问答 CLI | 实现 | `cli.py` |
| 08 | 提示词设计原则 | 实现 | `model/prompts.py` |
| 09 | Few-shot | 实现 | `prompt-v2` 比 `prompt-v1` 多一个示例，用作候选版本 |
| 10 | 分步执行与边界 | 实现 | 取证、起草、追问使用三套提示词 |
| 11 | Tool Calling | 实现 | `tools/registry.py`；采用 JSON 动作协议，换模型不需要改代码 |
| 12 | 流式响应与错误处理 | 部分 | 错误映射已实现；流式未用，因为报告必须先通过校验才能展示 |
| 13 | 模型评测 | 实现 | `evals/` |
| 14 | 天气与计算器助理 | 基础 | 工具调用练习 |

## 第 3–4 周：Agent 核心与工程化

| 课 | 主题 | 情况 | 位置或说明 |
|---|---|---|---|
| 15 | 什么是 Agent | 基础 | |
| 16 | 工作流与 Agent | 实现 | 外层工作流固定，取证阶段是 Agent |
| 17 | Agent Loop | 实现 | `runtime/investigator.py` |
| 18 | 状态机 | 实现 | `runtime/state.py` |
| 19 | 工具注册与 Schema | 实现 | `tools/registry.py` |
| 20 | 重试与终止条件 | 实现 | `runtime/budget.py` |
| 21 | 任务分解 Agent | 基础 | 决策中的 `plan` 字段 |
| 22 | 工程环境与 FastAPI | 实现 | `config.py`、`api/app.py` |
| 23 | 模型适配器 | 实现 | `model/client.py`、`model/openai_compat.py` |
| 24 | 工具执行层 | 实现 | `tools/gateway.py` |
| 25 | 文件与网页检索 | 部分 | 读取本地手册；网页检索未用，外网内容不可控且需求不需要 |
| 26 | 日志与 Trace | 实现 | `observability/trace.py` |
| 27 | 单元测试与 Mock | 实现 | `tests/`、`model/mock.py` |
| 28 | Agent API 服务 | 实现 | `api/app.py` |

## 第 5–6 周：知识库与记忆

| 课 | 主题 | 情况 | 位置或说明 |
|---|---|---|---|
| 29 | Embedding | 实现 | `rag/embedding.py`，教学用字符向量，不具备真正的语义理解 |
| 30 | 向量相似度 | 实现 | `rag/embedding.py` 的 `cosine` |
| 31 | 文档分块 | 实现 | `rag/chunking.py` |
| 32 | 向量数据库 | 部分 | 手册只有十几篇，SQLite 足够；规模变大后再换 |
| 33 | RAG | 实现 | `rag/store.py` |
| 34 | 引用溯源与幻觉 | 实现 | `runtime/validator.py`、`runtime/assessment.py` |
| 35 | 企业知识库问答 | 实现 | `rag/`、`runtime/followup.py` |
| 36 | 短期记忆 | 实现 | `runtime/context.py` 的 `recent_history` |
| 37 | 持久化记忆 | 实现 | `store/tasks.py` |
| 38 | 上下文压缩 | 实现 | `runtime/context.py` 的 `fit_evidence` |
| 39 | 会话状态 | 实现 | `tasks` 与 `task_history` 表 |
| 40 | 任务规划 | 实现 | 每轮根据观察调整 `plan` |
| 41 | Human-in-the-loop | 实现 | 补充信息、人工审核 |
| 42 | 多轮任务助手 | 实现 | 补充信息与追问共用一个对话入口 |

## 第 7–8 周：编排与企业集成

| 课 | 主题 | 情况 | 位置或说明 |
|---|---|---|---|
| 43 | 工作流编排 | 实现 | `runtime/engine.py` |
| 44 | 并发与异步 | 实现 | 同一轮工具并行执行，预算加锁 |
| 45 | LangGraph 对比 | 未用 | 只有一条主干和一个循环，自写状态机更容易看懂和测试 |
| 46 | 断点恢复 | 实现 | 每轮保存检查点 |
| 47 | 多 Agent 协作 | 未用 | 只有一个目标、一套权限；拆分只会增加成本和攻击面 |
| 48 | MCP | 实现 | `tools/mcp_server.py` |
| 49 | 研究与总结工作流 | 基础 | “并行收集后汇总”的结构 |
| 50 | SQL 数据访问 | 实现 | `tools/ops_data.py`：只读连接、参数绑定、查询时限 |
| 51 | 企业业务 API | 实现 | 统一适配器、超时、幂等键 |
| 52 | 认证与 RBAC | 实现 | `security/auth.py`、`security/policy.py` |
| 53 | 租户隔离 | 实现 | 查询、缓存、检索、结果复核四层 |
| 54 | 审批链 | 部分 | 单级审核、禁止自审、绑定内容摘要；没有高风险操作，不需要多级 |
| 55 | 审计日志 | 实现 | `security/audit.py` 哈希链 |
| 56 | 只读运营 Agent | 基础 | 同样的只读思路 |

## 第 9–10 周：安全与评测

| 课 | 主题 | 情况 | 位置或说明 |
|---|---|---|---|
| 57 | 提示词注入 | 实现 | 投毒手册、投毒工单与对应用例 |
| 58 | 工具与权限隔离 | 实现 | Agent 权限 = 用户权限 ∩ 任务服务及其依赖 |
| 59 | 敏感数据 | 实现 | 源头不取敏感列，再做脱敏 |
| 60 | 沙箱与最小权限 | 部分 | 容器非 root、去除能力；没有代码执行工具，不需要沙箱 |
| 61 | 输出校验 | 实现 | `runtime/parsing.py`、`runtime/validator.py` |
| 62 | 红队测试 | 实现 | `evals/adversary.py` |
| 63 | 安全加固实战 | 实现 | `tools/gateway.py` |
| 64 | 评测数据集 | 实现 | `evals/dataset.jsonl`，100 条 |
| 65 | 任务成功率 | 实现 | `evals/judge.py` |
| 66 | 回归评测 | 实现 | `evals/gates.py` 的 `compare` |
| 67 | 可观测性 | 实现 | Trace 与界面瀑布图 |
| 68 | 成本与延迟 | 实现 | `usage_ledger` 表、`observability/metrics.py` |
| 69 | 缓存降本 | 部分 | 只缓存手册检索；语义缓存未用，相似问题的现场状态可能完全不同 |
| 70 | 评测流水线 | 实现 | `evals/runner.py`、CI |

## 第 11–12 周：部署与毕业项目

| 课 | 主题 | 情况 | 位置或说明 |
|---|---|---|---|
| 71 | 架构分层 | 实现 | 接口 → 服务 → Runtime → 工具与模型 |
| 72 | 任务队列 | 实现 | `store/tasks.py`：租约、领取令牌、有限次恢复 |
| 73 | 数据库与消息系统 | 部分 | 队列与业务同库同事务，因此不需要 Outbox |
| 74 | Docker 部署 | 实现 | `Dockerfile`、`compose.yaml` |
| 75 | CI/CD | 实现 | `.github/workflows/ci.yml`、`release/manifest.py` |
| 76 | 监控与告警 | 实现 | `/metrics`、`deploy/` |
| 77 | 部署实战 | 实现 | API、Worker、Prometheus 组合 |
| 78 | 场景选择与 ROI | 实现 | `evals/roi.py` |
| 79 | 需求与验收标准 | 实现 | [需求与验收](requirements.md) |
| 80 | 知识库与业务集成 | 实现 | 统一证据格式，披露冲突与缺口 |
| 81 | 端到端 Capstone | 实现 | 整个项目 |
| 82 | 安全与评测验收 | 实现 | [验收报告](acceptance.md) |
| 83 | 灰度与回滚 | 实现 | `release/manager.py` |
| 84 | 最终答辩 | 实现 | 门禁结论 `BLOCK / HOLD / REVIEW` |

## 超出课程的部分

前端使用 React + Vite + TypeScript，课程没有讲授，是本项目的额外要求。
