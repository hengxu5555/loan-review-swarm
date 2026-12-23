# 01 架构设计

## 1.1 范围

**输入**：一笔对公贷款提款的材料包（一个目录，PDF/图片），包括授信批复、借款合同、担保合同、
提款申请书、受托支付申请书、交易合同、发票、收款人账户信息、收款方营业执照、股东会决议等。

**输出**：
1. 检查结果清单：每个检查项的 `PASS / FAIL / WARN / NEEDS_HUMAN / NOT_APPLICABLE`，每条附证据链。
2. 《放款审核意见书》：结论（建议放款 / 补件后放款 / 不予放款 / 提交人工）、问题清单、待补材料清单。
3. 审核口径库：人工裁决沉淀出的结构化规则，下次自动适用。

**不做**：对接任何真实银行系统；训练 OCR 或大模型；处理真实客户数据；放款记账。

**演示规模**：单笔 6–12 份单据、30–80 页；处理时长目标 ≤ 3 分钟/笔（蜂群模式），≤ 30 秒/笔（基线模式，不含抽取缓存未命中）。

## 1.2 分层

```mermaid
flowchart TB
  subgraph L5[交互层]
    WEB[审核工作台 web/]
    API[FastAPI api/]
  end
  subgraph L4[蜂群编排层 swarm/ — openJiuwen agent_teams]
    LEAD[主审 Leader]
    T1[批复条件解析员]
    T2[材料齐全审查员]
    T3[合同一致性审查员]
    T4[用途与受托支付审查员]
    T5[复核员]
    H[放款审核员 human_agent]
  end
  subgraph L3[工具层 mcp_server/]
    MCP[MCP: loan-review<br/>服务端护栏]
  end
  subgraph L2[审核内核]
    RULES[rules/ 确定性检查]
    SEM[semantic/ 语义判断]
    POL[policy/ 口径叠加]
    PIPE[pipeline/ 确定性编排]
  end
  subgraph L1[文档理解层]
    ING[ingest/ 导入与分类]
    PAR[parsing/ 文本块+坐标]
    EXT[extraction/ 字段抽取+归一化]
  end
  subgraph L0[数据层]
    DB[(SQLite)]
    FS[(文件存储 data/)]
  end
  WEB <--> API
  API --> LEAD
  API --> PIPE
  LEAD <--> T1 & T2 & T3 & T4 & T5
  LEAD <--> H
  T1 & T2 & T3 & T4 & T5 --> MCP
  MCP --> RULES & SEM & POL & EXT
  PIPE --> RULES & SEM & POL & EXT
  ING --> PAR --> EXT
  EXT & RULES & POL --> DB
  ING & PAR --> FS
```

| 层 | 模块 | 职责 | 依赖 LLM |
|---|---|---|---|
| L0 | `store/` | 案件、单据、字段、发现、口径、裁决、发票登记簿的持久化 | 否 |
| L1 | `ingest/` | 读取材料包、算 sha256、单据分类（文件名/关键词规则优先，LLM 兜底） | 兜底 |
| L1 | `parsing/` | PDF 文本层 → 带 bbox 的词块；扫描页走 OCR（可选）；渲染页图给前端 | 否（OCR 除外） |
| L1 | `extraction/` | 按 `specs/<doc_type>.yaml` 抽字段；正则/版式规则优先，LLM 结构化输出兜底；归一化；字段→证据锚定 | 是 |
| L2 | `rules/` | 确定性检查项，纯函数 | 否 |
| L2 | `semantic/` | 用途匹配、主营业务匹配、批复条件语义映射 | 是 |
| L2 | `policy/` | 口径 DSL、求值、叠加到检查结果 | 否（提案生成除外） |
| L2 | `review/` | 审核引擎：按检查项调度 rules / semantic，叠加口径，写库；pipeline 与 MCP 共用 | 经 semantic |
| L2 | `pipeline/` | 不经蜂群、按固定顺序跑完全部检查：评测基线、蜂群失败时兜底 | 仅经 L1/semantic |
| L3 | `mcp_server/` | 把 L1/L2 能力包装成 MCP 工具；在服务端强制执行护栏 | 否 |
| L4 | `swarm/` | `TeamAgentSpec`、角色提示词、运行器、团队事件 → SSE、人机桥 | 是 |
| L5 | `api/`、`web/` | 案件管理、任务板、证据高亮、人工裁决、口径库、评测看板 | 否 |

## 1.3 核心数据流（一笔业务）

```mermaid
sequenceDiagram
  autonumber
  participant U as 审核员(Web)
  participant A as API
  participant P as L1 导入/解析/抽取
  participant L as 主审 Leader
  participant M as 成员 Teammates
  participant S as MCP loan-review
  participant H as human_agent
  U->>A: 上传材料包 / 选择样例案件
  A->>P: ingest → parse → extract（可缓存）
  P-->>A: CaseFacts 就绪，case.status=EXTRACTED
  A->>L: TeamAgent.stream({"query": 案件启动指令})
  L->>M: create_task × N（固定任务图，scheduled 派发）
  M->>S: case.get_facts / rules.run / evidence.get / semantic.judge
  S-->>M: Finding[]（引擎结论 + 证据）
  M->>S: findings.annotate（只能补充说明或升级为 NEEDS_HUMAN）
  M-->>L: member_complete_task
  L->>M: 复核员投票（task verification）
  L->>H: 升级 NEEDS_HUMAN 项（send_message）
  H-->>A: Web 上裁决（采纳/改判/要求补件，可勾选“沉淀为口径”）
  A->>L: human_agent_say(裁决摘要)
  A->>S: decisions.record / policy.propose
  L->>S: report.render
  L-->>A: 意见书定稿，case.status=DECIDED
  A-->>U: SSE 推送全过程事件
```

## 1.4 运行拓扑

| 进程 | 入口 | 端口 | 说明 |
|---|---|---|---|
| MCP 服务 | `python -m loanreview.mcp_server` | 8765 | FastMCP，`streamable-http`，路径 `/mcp` |
| API | `uvicorn loanreview.api.app:app` | 8000 | 内含蜂群运行器：每个案件一个 `TeamAgent` 实例，`spawn_mode="inprocess"` |
| Web | `pnpm dev`（`web/`） | 5173 | Vite 代理 `/api` → 8000 |
| 可观测（可选） | `deploy/docker-compose.yml` | 3000 | Langfuse + OTel Collector |

单机即可演示。蜂群用 `inprocess` 派生成员，传输层自动为进程内消息总线，不需要 ZeroMQ。

## 1.5 案件状态机

```mermaid
stateDiagram-v2
  [*] --> RECEIVED
  RECEIVED --> INGESTED: ingest 完成
  INGESTED --> EXTRACTED: 抽取完成
  EXTRACTED --> REVIEWING: 启动 pipeline 或 swarm
  REVIEWING --> AWAITING_HUMAN: 存在 NEEDS_HUMAN
  REVIEWING --> DRAFTED: 无待裁决项
  AWAITING_HUMAN --> REVIEWING: 裁决回传
  DRAFTED --> DECIDED: 审核员确认意见书
  DECIDED --> [*]
  REVIEWING --> FAILED: 蜂群异常/超时
  FAILED --> REVIEWING: 以 pipeline 兜底重跑
```

状态迁移只能经 `store/case_repo.py::transition(case_id, to)`，非法迁移抛 `InvalidTransition`。

## 1.6 关键设计决策（ADR 摘要）

| # | 决策 | 理由 | 放弃的方案 |
|---|---|---|---|
| ADR-1 | 规则判、模型查、人裁决 | 金融场景要求结论可复现、可审计；LLM 只放在无法写成规则的环节 | 全部交给 LLM 判断（不可复现、误放行风险） |
| ADR-2 | 工具通过 MCP 暴露，护栏在服务端 | 蜂群、WorkSwarm 桌面端、Claude Code 调试都能复用同一套工具；护栏不依赖提示词自觉 | 每个 agent 内嵌 LocalFunction（无法跨形态复用） |
| ADR-3 | `agent_teams` 用 `team_mode="predefined"` + `dispatch_mode="scheduled"` + 任务复核 | 放款审核岗位固定、步骤固定，需要可预期的派发和四眼复核；保留 LLM 在异常调查上的自主性 | `autonomous` 抢单模式（顺序不可控） |
| ADR-4 | 双编排：`pipeline`（确定性）与 `swarm`（蜂群） | 基线用于评测对照、回归与兜底；蜂群价值用“基线漏掉、蜂群补回”的数量来证明 | 只有蜂群（出错无兜底、无对照） |
| ADR-5 | 审核口径用 JSON DSL 落库，而非只写进提示词 | 口径生效必须确定、可回滚、可审计；同时同步一份到 openJiuwen Skill 演进，供模型理解 | 仅依赖 Skill 自演进（效果不可保证） |
| ADR-6 | 证据坐标统一用 PDF 坐标系（pt，左上原点，页码从 1 开始） | 前端 pdf.js 高亮、评测定位比对都用同一套坐标 | 每种解析器各用各的坐标 |
| ADR-7 | 持久化用 SQLite（SQLModel） | 单机演示、零运维；openJiuwen 团队存储也默认支持 sqlite | Postgres（演示阶段不需要） |

## 1.7 技术选型

| 领域 | 选型 | 版本约束 | 备注 |
|---|---|---|---|
| 语言 | Python | 3.11.x | |
| 智能体框架 | openjiuwen | ==0.1.19.post2 | `agent_teams`、`core.single_agent`、`core.foundation.tool` |
| 数据契约 | pydantic | v2 | |
| 持久化 | sqlmodel + SQLite | | openjiuwen 已依赖 sqlmodel |
| MCP 服务 | fastmcp | 与 openjiuwen 依赖一致（2.14+，<4） | |
| Web 后端 | FastAPI + uvicorn + sse-starlette | | |
| PDF 文本与坐标 | pdfplumber | openjiuwen 已依赖 | `extract_words()` 取词块 bbox |
| 页图渲染 | pypdfium2 | | 给前端缩略图与 OCR |
| OCR（可选） | PaddleOCR 或 视觉大模型 | | 扫描页才用；默认关闭 |
| 结构化输出修复 | json-repair | openjiuwen 已依赖 | |
| 合成数据 | reportlab + Faker(zh_CN) + Pillow | | 中文字体用 Noto Sans SC（SIL OFL） |
| 前端 | React 18 + Vite + TypeScript + Tailwind + pdfjs-dist | | |
| 测试 | pytest + pytest-asyncio + hypothesis（归一化函数） | | |
| 质量 | ruff + mypy | | |
| 可观测 | openJiuwen OTel tracer → Langfuse | | 可选 |

## 1.8 配置（`.env`）

```
LLM_PROVIDER=openai                 # openJiuwen client_provider，OpenAI 兼容接口
LLM_API_BASE=https://...            # DeepSeek / 通义 / 盘古等兼容地址
LLM_API_KEY=sk-...
LLM_MODEL_MAIN=...                  # 主审、成员共用
LLM_MODEL_EXTRACT=...               # 抽取用（可用更便宜的模型）
VLM_MODEL=...                       # 扫描页/签章判断（可选）
MCP_URL=http://127.0.0.1:8765/mcp
DB_URL=sqlite:///./var/loanreview.db
TEAM_DB_URL=sqlite:///./var/team.db
DATA_DIR=./data
ORCHESTRATION_MODE=swarm            # swarm | pipeline
OPENJIUWEN_HOME=./var/openjiuwen    # 蜂群运行时文件目录，不设会写到用户主目录
SWARM_TOKEN_BUDGET=400000           # 单笔蜂群 token 上限，超出降级 pipeline
SEMANTIC_PASS_THRESHOLD=0.85        # 语义判断低于该置信度一律 NEEDS_HUMAN
ENTRUSTED_PAYMENT_THRESHOLD=        # 受托支付金额门槛，按示例银行配置，必须显式设置
```

配置类：`src/loanreview/config.py`（`pydantic-settings`），启动时校验，缺项直接报错。

## 1.9 非功能要求

- **可复现**：同一材料包、同一口径版本、`pipeline` 模式下两次运行结果逐字段一致（LLM 抽取结果按 sha256 缓存）。
- **可审计**：每条 `Finding` 记录 `produced_by`（规则 ID 版本 / agent 成员名 / 人工）、`policy_refs`、时间戳；全部写库，不可删除，只能追加新版本。
- **安全护栏**：BLOCKER 级检查项不可被口径降级；蜂群无法把引擎判 FAIL 的项改成 PASS（服务端拒绝）。
- **成本**：单笔蜂群模式 token 预算可配（`SWARM_TOKEN_BUDGET`）；运行器累计模型返回的 usage，超预算即中止并降级为 pipeline。

## 1.10 2026-10-22 本地实现修订

原章节描述目标架构；当前可运行范围以 `11-architecture-review.md` 与 `12-implementation-status.md` 为准。
用户确认本轮先完成本地流程，模型稍后配置。所有未知视觉/语义项交人工，swarm入口明确回退pipeline。

- 主审只能起草，DECIDED只由工作台确认定稿产生；人工裁决不经MCP写入。
- DRAFTED允许重新进入REVIEWING；导入阶段可FAILED；DECIDED不可重跑。
- 无模型配置可启动pipeline；门槛缺失产生NEEDS_HUMAN，不使用隐含银行门槛。
- findings按case/check/subject追踪，口径引用含版本，幂等与可复现排除审计ID/时间。
- 本地API不实现多租户或真实审核员身份认证，不用于外网部署。
