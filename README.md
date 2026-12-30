# OpsAgent：企业智能运维故障分析助手

[AI Agent 从零到企业实战](https://junsong.github.io/AI-Agent-Lessons/)课程第 12 周的毕业项目，把 84 课的方法落到一个能运行、能测试、能部署的系统里。

工程师提交故障工单后，OpsAgent 自动查询监控、日志、变更、故障手册和历史工单，生成一份每条事实都能查到出处的分析报告，再交给值班负责人审核。它**只读**：不会重启服务、执行命令或修改配置。

> 企业数据全部是模拟的，不连接任何真实生产环境。

## 快速开始

需要 Python 3.11+ 和 Node.js 20.19+（或 22.12+）。默认使用 Mock 模型，不需要密钥。

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
(cd web && npm ci && npm run build)
python -m opsagent.cli serve
```

打开 <http://127.0.0.1:8000>，按下面的顺序体验：

1. 选择“林工”，为**订单数据库**提交工单：“连接超时，下单接口大量失败”。
2. 查看报告。点击 `M1` 等编号，可定位到对应证据。
3. 追问“当前连接池使用率是多少？”，再问一个证据里没有答案的问题。
4. 切换成“陈主管”审核报告，然后查看审计日志。

更多场景见[实验指南](docs/labs.md)。前端开发时另开终端运行 `cd web && npm run dev`。

## 接入真实模型

支持任何 OpenAI 兼容接口。复制 `.env.example` 为 `.env`，填写后重启服务：

```ini
MODEL_PROVIDER=openai
MODEL_NAME=模型名
OPENAI_BASE_URL=https://你的服务地址/v1
OPENAI_API_KEY=你的密钥
```

单价也要改成服务商的实际价格，否则成本统计和预算上限没有意义。`.env` 不会进入 Git 或镜像。

`OPENAI_BASE_URL` 填服务根地址（如 `https://…/v1`）或完整的 `…/chat/completions` 地址都可以。

**Mock 模型只按关键词规则输出，没有推理能力。** 它能验证流程、权限和安全机制，不能证明分析质量。接入真实模型后必须重新评测。真实模型的评测结果见[验收报告](docs/acceptance.md#真实模型评测)。

## 它是怎么工作的

```mermaid
flowchart LR
    U[工程师] --> API[FastAPI]
    API --> Q[(任务队列)]
    Q --> W[Worker]
    W --> I{取证循环}
    I -->|模型提出请求| G[工具网关]
    G -->|授权后的只读数据| I
    I -->|证据不足| N[请求补充信息]
    I -->|证据充分| D[起草报告]
    D --> V{程序校验}
    V -->|不通过，最多 3 次| D
    V -->|通过| R[人工审核]
```

外层流程固定，只有“下一步查什么”由模型决定，每次请求都要经过程序授权。设计取舍见[架构设计](docs/architecture.md)。

## 测试与评测

```bash
python -m unittest discover -s tests -t .   # 单元与集成测试
python -m evals.runner                      # 100 条评测 + 发布门禁
python -m evals.ops_sec_001                 # OPS-SEC-001 修复前后对照
python -m evals.roi                         # ROI 测算
```

评测报告写入 `evals/reports/`。门禁结论有三种：`BLOCK`（安全问题）、`HOLD`（质量或样本不足）、`REVIEW`（可以提请人工批准）。

## 部署

```bash
docker compose up -d --build                  # API + Worker
docker compose --profile monitoring up -d     # 可选：Prometheus
```

正式使用前必须设置 `OPSAGENT_DEMO=0` 并接入企业 SSO。灰度与回滚见[发布手册](docs/release.md)。

## 目录

| 目录 | 内容 |
|---|---|
| `opsagent/runtime` | 状态机、取证循环、预算、校验、追问 |
| `opsagent/tools` | 工具注册、网关、数据适配器、MCP Server |
| `opsagent/rag` | 分块、向量化、检索 |
| `opsagent/model` | 模型接口、网关、提示词、Mock |
| `opsagent/security` | 认证、权限、脱敏、审计 |
| `opsagent/release` | 发布清单、灰度、回滚 |
| `opsagent/seeds` | 模拟企业数据 |
| `evals` | 数据集、对抗模型、判分器、门禁 |
| `web` | React + Vite + TypeScript 界面 |

## 文档

- [课程对照表](docs/course-map.md)：84 课分别用在哪里，哪些有意没用
- [需求与验收](docs/requirements.md)：PRD、权限矩阵、需求追踪、ROI
- [架构设计](docs/architecture.md)
- [安全与评测验收报告](docs/acceptance.md)
- [发布与回滚手册](docs/release.md)
- [实验指南](docs/labs.md)

代码使用 [MIT 许可](LICENSE)。
