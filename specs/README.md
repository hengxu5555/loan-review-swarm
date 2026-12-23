# Specs 索引：放款审核蜂群（智能体）

Spec 驱动：每个模块三份文件。

| 文件 | 回答的问题 | 写法 |
|---|---|---|
| `requirements.md` | 智能体要表现成什么样、怎么算对 | 用户故事 + EARS 验收标准（`当…时，<主体>应…`），编号 `<前缀>-R<n>.<m>` |
| `design.md` | 怎么实现 | 角色卡 / 上下文布局 / 工具 JSON Schema / Skill 内容 / 编排协议 / 评测器，细到文件、函数签名与文案 |
| `tasks.md` | 按什么顺序做 | 勾选任务，编号 `<前缀>-T<n>`，写明文件、先写的测试或评测用例、验证命令、对应需求 |

阅读顺序：`constitution.md` → `00-agent-system` → 其余按需。

## 模块

| 目录 | 内容 | 前缀 | 交付物位置 |
|---|---|---|---|
| `00-agent-system` | 审核任务定义、成功标准、智能体拓扑、一次审核的运行过程、两种运行时 | SYS | — |
| `10-agents` | 6 个智能体的角色卡（完整系统提示词）与成员间通信协议 | AGT | `agents/roles/*.md` |
| `20-context-memory` | 每个智能体每一步的上下文组成、预算与压缩；记忆、口径沉淀、Skill 演进 | CTX | `skills/*/evolutions.json`、口径库 |
| `30-tools` | MCP 服务 `lr`：25 个工具的 JSON Schema、返回格式、报错文案、护栏；工具背后的校验器、规则、语义判定、意见书 | TL | `src/loanreview/` |
| `40-skills` | 6 个角色 Skill 的完整内容 + Swarm Skill 团队技能包 | SKL | `skills/` |
| `50-orchestration` | 团队配置、任务图、复核协议、人机交互、权限、失败降级、预算 | ORC | `deploy/workswarm/`、`src/loanreview/harness/` |
| `60-evals` | 合成案件与答案、无界面评测运行器、模拟审核员、结果/轨迹/说明质量评分 | EVL | `datagen/`、`evals/` |
| `70-runtime` | WorkSwarm 安装配置、演示脚本、链路追踪、开源打包 | RT | `deploy/`、`README.md` |

## 依赖与周计划

```mermaid
flowchart LR
  TL[30 工具] --> AGT[10 智能体]
  TL --> SKL[40 Skill]
  AGT --> ORC[50 编排]
  SKL --> ORC
  CTX[20 上下文与记忆] --> AGT
  EVL[60 评测] --> AGT
  ORC --> RT[70 运行时]
  EVL --> RT
```

| 周 | 内容 | 周末里程碑 |
|---|---|---|
| 0（提前） | ORC-T1 运行时冒烟（S1–S9）；EVL-T1~T4 合成数据；SYS-T1~T4 | 冒烟结论回填 50 设计；26 笔 dev + evolution 案件 |
| 1 | TL-T1~T8（读单据、行号、扫描转写、原文佐证、签章、事实组装） | 一个通用智能体能把 dev-001 字段全部提交通过 |
| 2 | TL-T9~T16（规则、判定器、意见书、MCP 服务与角色端点）；ORC-T4~T8；EVL-T11 | `make eval-rules` 100%；SDK 中单个审查员跑通 dev-002 |
| 3 | AGT-T2~T8、SKL 全部；EVL-T5~T10 | `make eval SPLIT=dev` 出报告，BLOCKER 误放行 0 |
| 4 | CTX 全部（口径、演进）；ORC-T9 WorkSwarm 配置；RT-T1~T4 | WorkSwarm 中完整演示一笔 + 演进集 E1→E2 |
| 5 | 按评测迭代提示词与 Skill（只用 dev）；冻结后 EVL-T12 一次性评测 | 指标达标；最终报告入库 |
| 6 | RT-T5~T7：开源打包、视频、技术报告 | 提前两天提交 |

已完成（骨架阶段已写并验证）：`harness/roles.py`、`harness/settings.py`、`harness/team_spec.py`（构建测试通过）、`flows/loan_review.py`（MockBackend 跑通）、`schemas/`、`rules/payment.py::C-USE-004`（参考实现）。

## 可追溯

测试函数或评测用例的 docstring 写需求编号（如 `"""TL-R3.2"""`）。`scripts/trace.py` 列出未被覆盖的验收标准。
