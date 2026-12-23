# 70 运行时与交付 · 设计

## 1. 交付形态

| 交付物 | 给谁 | 内容 |
|---|---|---|
| WorkSwarm 安装包 | 评委 / 使用者 | 7 个 Skill（6 个角色 Skill + 团队 Skill）+ MCP 服务 + 配置片段；装好后在团队模式一句话发起审核 |
| 开源仓库 | 评委 / 社区 | 源码、Spec、合成数据生成器、评测器、最终评测报告 |
| 演示视频（≤ 3 分钟） | 评委 | WorkSwarm 中审核一笔 + 口径沉淀生效 |
| 技术报告 / PPT | 评委 | 架构、智能体设计、评测结果、合规声明、生态使用清单 |

## 2. 安装（`make install`，写进 README“部署”节）

```bash
uv sync                                   # Python 3.11；依赖锁在 uv.lock
make data                                 # 生成 dev + evolution 合成案件到 data/（不入库）
make install-skills                       # 复制 skills/* 到 WorkSwarm 工作区 skills/，写 skills-visibility.json
make install-mcp                          # 打印 deploy/workswarm/config.snippet.yaml（已替换本机路径），提示粘贴位置
```
`scripts/install_skills.py`：
- 目标目录从 `JIUWENSWARM_HOME`（默认 ORC-T1 实测路径）推导；已存在同名 Skill 时先备份为 `<name>.bak-<日期>`。
- 安装前跑 `make check-skill`（Swarm Skill 与角色卡一致）。
- 安装后打印“在团队模式中输入：请使用 loan-disbursement-review 技能审核 <仓库绝对路径>/data/dev/dev-002”。

`python -m loanreview.mcp_server --check`：不启动服务，只检查 LR_HOME 可写、LR_ALLOWED_ROOTS 存在、判定器与视觉模型密钥已配置、能列出 25 个工具；输出逐项 ✓/✗。

## 3. 配置与密钥

| 变量 | 用途 | 位置 |
|---|---|---|
| `LR_MODEL_MAIN__*`、`LR_MODEL_READER__*` | SDK 运行时的智能体模型 | `.env`（WorkSwarm 中由其自身模型配置提供） |
| `LR_MODEL_JUDGE__*`、`LR_MODEL_VLM__*` | 工具内判定器、扫描转写与签章复核 | `.env` / WorkSwarm MCP env |
| `LR_HOME`、`LR_ALLOWED_ROOTS` | 状态库与输出目录；可读材料根目录 | 同上 |
| `SEMANTIC_THRESHOLD=0.85` | 判定器置信度门槛 | 同上 |
| `SWARM_TOKEN_BUDGET=600000`、`SWARM_CASE_TIMEOUT_S=900` | SDK 运行预算 | `.env` |
| `OPENJIUWEN_HOME` | 框架运行文件位置（不落仓库） | `.env` |
| `OTEL_EXPORTER_OTLP_ENDPOINT`（可选） | 链路追踪 | `.env` |

`.env.example` 只含变量名与假值；`detect-secrets` 预提交钩子；日志与轨迹中不打印任何 `*_API_KEY`（`harness/trajectory.py` 写入前过滤键名含 key/token/secret 的字段）。

## 4. 可观测

- 必选：MCP 审计表（每次工具调用）、SDK 轨迹 JSONL、评测报告。
- 可选：openJiuwen 的 `core.observability` 轨道 + OTel → 本地 Langfuse（`deploy/observability/docker-compose.yaml`），用于演示“谁在什么时候调用了什么”。默认关闭，通过 `LR_TRACING=1` 打开。
- WorkSwarm 中：任务板 + 对话即可，演示不依赖追踪。

## 5. 演示脚本（视频 ≤ 3 分钟，案件 dev-002 + 演进集 E1/E2）

| 时间 | 画面 | 旁白要点 |
|---|---|---|
| 0:00–0:15 | 材料文件夹（12 个中性文件名 PDF，含扫描页） | 放款审核要看十几份单据、20 个检查点 |
| 0:15–0:35 | WorkSwarm 团队模式输入一句话；主审回执；任务板出现 6 个任务 | 主审编排，6 个智能体分工 |
| 0:35–1:05 | 单据录入员读单据、提交字段，一次被拒收（未引用原文）后修正 | 每个字段必须引用原文，工具核对，杜绝编造 |
| 1:05–1:35 | 三个审查员并行；用途审查员发现收款人与卖方不一致；挑战者复核 | 规则在工具里跑，智能体调查并写说明 |
| 1:35–2:05 | 主审发出待裁决清单；审核员回复；`decision_record` 弹窗确认 | 裁决来自人，系统强制 |
| 2:05–2:25 | 意见书（结论、问题、待补材料、原文引用） | 结论由规则推导，可追溯 |
| 2:25–2:50 | 演进集 E1：审核员改判并“沉淀为口径”→ E2 自动通过；E5 陷阱不被放行 | 越用越懂本行口径，且不会乱放行 |
| 2:50–3:00 | 评测报告一页：BLOCKER 误放行 0、结论准确率、令牌 | 有评测、可复现 |

录制前检查清单（`deploy/demo/checklist.md`）：清空 LR_HOME；预跑一次确认无异常；关闭通知；屏幕上不出现任何真实机构名称、个人账号与密钥。

## 6. 开源与合规

| 要求 | 做法 | 检查 |
|---|---|---|
| Apache-2.0 | 根目录 `LICENSE`；源码文件头 SPDX 标识 | `make check-oss` |
| 第三方依赖声明 | `THIRD_PARTY.md` 由 `scripts/gen_third_party.py` 从 `uv.lock` 生成（名称、版本、许可证、来源），人工补“作用” | 同上 |
| 第三方代码 ≤ 30% | 第三方只以依赖引入，仓库内不拷贝第三方源码 | `scripts/count_loc.py` 统计自写代码行数写入技术报告 |
| README 7 节 | 名称、介绍、架构、场景、依赖、部署、快速上手 | `make check-oss` 检查标题 |
| 提交历史 | 小步提交，提交信息带任务号（如 `TL-T6: grounding for amounts`），禁止 force push | — |
| 无客户信息 | 禁用词钩子（SYS-T2，词表在本机不入库）；全部数据由 datagen 生成 | 预提交钩子 |
| 既有项目申报 | 技术报告写明：参赛期间新开发；经所在公司同意；未使用公司或客户的代码、文档、数据、模型与系统环境；业务规则依据公开法规与通用审核实践自行设计 | 人工 |
| 数据合规说明 | 来源（程序生成、种子固定）、无真实个人信息、规模、测试集隔离证据（`data/test/.opened` 时间戳） | 人工 |
| 模型声明 | 智能体模型、判定器、视觉模型的名称、版本、提供方、调用方式；openJiuwen 与 FastMCP 版本 | 人工 |

### 6.1 openJiuwen 生态使用清单（写进技术报告）

| 能力 | 用法 | 位置 |
|---|---|---|
| Agent Team（predefined + scheduled） | 主审 + 5 名成员，每案一个临时团队 | `skills/loan-disbursement-review`、`harness/team_spec.py` |
| 任务复核（verifier / challenger） | 5 个任务挂复核，用途审查加挑战者 | `skills/lr-chief` 第 1 节 |
| Swarm Skill | 团队技能包，可发布 | `skills/loan-disbursement-review/` |
| Skill 与 Skill 自演进 | 6 个角色 Skill；evolutions.json 人工批准后回写 | `skills/lr-*` |
| MCP 工具 | 25 个审核工具；SDK 中按角色端点裁剪 | `src/loanreview/mcp_server/` |
| 权限（ask） | 裁决、口径生效、定稿必须人工确认 | `deploy/workswarm/config.snippet.yaml`、`core.confirm_interrupt` |
| SwarmFlow | 备选确定性编排 | `flows/loan_review.py` |
| 上下文引擎 | 长单据压缩与恢复 | 配置片段 `context_engine` |

## 7. 持续集成（`.github/workflows/ci.yml`）

不调用任何模型、不需要密钥：`ruff` → `mypy --strict` → `pytest`（L0）→ `make check-skill` → `make lint-skills` → `make eval-rules SPLIT=dev`（判定器用缓存文件 `evals/cache/judge_dev.jsonl`）→ `make check-oss`。
需要模型的评测（L2–L5）在本机运行，报告入库 `evals/reports/accepted/`。
