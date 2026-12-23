# 00 智能体系统 · 设计

## 1. 智能体拓扑

```mermaid
flowchart TB
  U((放款审核员<br/>WorkSwarm 对话中的用户<br/>HOTS 指挥官)) <--> CR
  subgraph Team[团队：lr_<case_id>]
    CR[chief_reviewer 主审<br/>leader]
    DC[doc_clerk 单据录入员]
    CA[condition_analyst 批复条件解析员]
    CP[completeness_reviewer 材料齐全审查员]
    CT[contract_reviewer 合同一致性审查员]
    PY[payment_reviewer 用途与受托支付审查员]
  end
  CR -- create_task / send_message --> DC & CA & CP & CT & PY
  DC & CA & CP & CT & PY -- MCP --> S[(MCP 服务 lr<br/>案件状态 = 共享黑板)]
  CR -- MCP --> S
```

| 智能体 | 一句话职责 | 读单据 | 写入工具状态 | 负责检查项 |
|---|---|---|---|---|
| chief_reviewer | 立案、派活、升级、记录裁决、出意见书 | 否（只看概览） | 裁决、口径草案、意见书摘要 | 无 |
| doc_clerk | 识别每份单据类型并录入全部字段 | 是，全部单据 | 单据类型、字段、签章检查请求 | 无 |
| condition_analyst | 把批复条件拆成可检查项，做批复类检查 | 是，仅批复 | 批复条件、说明 | C-APR-001/002/003 |
| completeness_reviewer | 材料齐全与有效 | 按需 | 说明、升级 | C-DOC-001/002/003 |
| contract_reviewer | 合同与批复一致、版本、签章、合同日期 | 按需 | 说明、升级 | C-CON-001~005、C-DATE-002 |
| payment_reviewer | 用途、发票、受托支付 | 按需 | 说明、升级 | C-USE-001~007、C-DATE-001 |
| 放款审核员（人） | 裁决、批准口径、确认定稿 | 自行查看 | 通过主审调用 `ask` 权限工具确认 | — |

为什么单设“单据录入员”：字段录入是后续所有检查的前提，集中由一个智能体按统一字段规格完成，审查员只在调查时按需读原文，避免五个智能体重复通读全部单据（上下文和 token 都省一半以上）。

## 2. 分工与决定权

| 决定 | 谁做 | 依据 |
|---|---|---|
| 某份文件是什么单据 | doc_clerk 提交，工具校验枚举与原文引用 | `doc_classify` |
| 字段值是多少 | doc_clerk 提交，工具校验格式与原文佐证 | `fields_submit` |
| 批复条件有几条、各是什么类别 | condition_analyst 提交，工具校验 | `conditions_submit` |
| 确定性检查项结论 | 工具（规则） | `checks_run` |
| 语义检查项结论 | 工具内固定的判定器（LLM，温度 0，缓存） | `semantic_judge` |
| 结论是否需要人工 | 工具（置信度不足、缺字段、口径冲突）或成员调查后升级 | `finding_escalate` |
| 待定项最终结论 | 人 | `decision_record`（ask） |
| 口径是否生效 | 人 | `policy_activate`（ask） |
| 意见书结论 | 工具 | `report_draft` → `derive_verdict` |

## 3. 一次审核的运行过程

```mermaid
sequenceDiagram
  autonumber
  participant U as 审核员
  participant CR as 主审
  participant DC as 单据录入员
  participant CA as 批复条件解析员
  participant R as 三个审查员
  participant S as MCP lr
  U->>CR: 审核 /path/to/case
  CR->>S: case_open(path)
  CR->>DC: 任务 docs：识别并录入全部单据
  DC->>S: doc_read / doc_classify / field_spec / fields_submit / seal_inspect（循环至无缺项）
  Note over DC,S: 复核方 verifier 抽查录入（任务复核）
  CR->>CA: 任务 cond（依赖 docs）
  CA->>S: conditions_candidates / conditions_submit / checks_run / semantic_judge
  CR->>R: 任务 completeness（依赖 cond）、contract、payment（依赖 docs）
  R->>S: checks_run / semantic_judge / finding_detail / doc_read / finding_annotate / finding_escalate
  Note over R,S: verifier 复核；payment 另有 challenger
  CR->>S: findings_list(open_only)
  CR->>U: 【待裁决】清单
  U->>CR: 逐项裁决
  CR->>S: decision_record × n（每次审核员确认）
  CR->>S: report_draft → report_render
  CR->>U: 结论 + 问题 + 待补材料 + 意见书路径
```

阶段与案件状态（状态由工具维护，`case_overview` 可查）：

| 阶段 | 案件状态 | 进入条件 | 退出条件 |
|---|---|---|---|
| P0 立案 | `opened` | `case_open` 成功 | 任务创建完 |
| P1 识别与录入 | `extracting` | docs 任务开始 | 所有单据已分类，所有必填字段已接受或已标记“原文缺失” |
| P2 批复条件 | `reviewing` | cond 任务开始 | 条件已提交，G1 检查已运行 |
| P3 并行审查 | `reviewing` | 三个审查任务开始 | 三个任务复核通过 |
| P4 人工裁决 | `awaiting_human` | 存在 `needs_human` | 全部已裁决 |
| P5 意见书 | `drafted` | `report_draft` 成功 | 审核员确认定稿（`report_finalize`，ask） → `decided` |

## 4. 两种运行时

| | WorkSwarm（演示与真实使用） | SDK 评测运行时（回归与指标） |
|---|---|---|
| 启动 | 用户在团队模式对话：“请使用 loan-disbursement-review 技能审核 <路径>” | `make eval SPLIT=dev` |
| 团队组建 | 主审按 Swarm Skill `loan-disbursement-review` 的 roles 组建 | `TeamAgentSpec(team_mode="predefined", ...)` 预置同样 6 个角色；`agents` 按成员名各给一份 DeepAgentSpec |
| 角色提示词 | 来自 Swarm Skill `roles/*.md`（由 `agents/roles/*.md` 生成） | 直接读 `agents/roles/*.md` |
| Skill | 安装到 WorkSwarm 工作区 `skills/` | `core.skill_use` 轨道指向仓库 `skills/`，`enabled_skills` 只含本角色 Skill，`include_tools=False` |
| MCP | `config.yaml` 注册服务 `lr`（stdio，全部工具） | `DeepAgentSpec.mcps`（streamable-http），每个成员连 `/r/<role>/mcp`，只见自己的工具 |
| 人 | 真人是对话用户，在对话中裁决；`permissions.tools` 的 ask 弹窗确认 | 模拟审核员按 `ground_truth.json` 的 `human_answers` 作为用户回复；主审的 `core.confirm_interrupt` 中断由模拟审核员审批 |
| 观测 | WorkSwarm 任务板与对话 | 运行轨迹 JSONL + 评测报告 |

角色卡、Skill、工具服务是同一份代码与文件；`scripts/build_swarm_skill.py` 把 `agents/roles/*.md` 转写为 Swarm Skill 的 `roles/*.md` 格式，保证两边一致。

## 5. 仓库结构

```
agents/
  roles/                       # 6 张角色卡 = 系统提示词唯一来源（10-agents）
  protocol.md                  # 成员间消息与任务结果格式
skills/
  lr-doc-clerk/ lr-condition/ lr-completeness/ lr-contract/ lr-payment/ lr-chief/   # 角色 Skill（40-skills）
  loan-disbursement-review/    # Swarm Skill 团队技能包（由脚本生成 roles/，其余手写）
src/loanreview/
  schemas/                     # 契约
  store/                       # SQLite 案件状态
  docs/                        # 读单据：文本层、行号、OCR、签章检测
  fields/                      # 字段规格、归一化、原文佐证校验
  rules/                       # 20 个检查项中的确定性部分
  judge/                       # 语义判定器（工具内 LLM）
  policy/                      # 口径 DSL、求值、提案
  report/                      # 结论推导、意见书渲染
  mcp_server/                  # 25 个 MCP 工具、角色端点与护栏（30-tools）
  harness/                     # SDK 评测运行时：TeamAgentSpec、运行器、模拟审核员（50/60）
flows/                         # 备选编排：SwarmFlow 脚本（50-orchestration §8）
datagen/                       # 合成案件（60-evals）
evals/                         # 评测运行器、评分器、报告（60-evals）
deploy/workswarm/              # config.yaml 片段、权限、安装脚本（50 §5、70-runtime）
spikes/                        # ORC-T1 运行时冒烟记录与探针脚本
specs/
```

## 6. 关键设计决策

| # | 决策 | 理由 | 放弃的方案 |
|---|---|---|---|
| D1 | 智能体读单据，工具做“原文佐证”校验 | 不用为每种单据写抽取程序；靠引用行号 + 工具校验杜绝编造 | 写死的抽取程序（工作量大、版式一变就坏） |
| D2 | 案件状态放在 MCP 服务里当共享黑板 | 成员之间不靠长消息传数据；任何成员随时可查到最新字段与结论；可审计 | 通过 send_message 传递字段（易丢、占上下文） |
| D3 | 确定性检查在工具里跑，智能体负责调查与说明 | 结论可复现；智能体的价值放在规则做不了的地方 | 让智能体自己比对金额日期 |
| D4 | 语义判定放在工具内的固定判定器 | 判定提示词、温度、缓存都受控；成员自报置信度不可靠 | 成员自行判断“品名与用途是否匹配” |
| D5 | 主审驱动的 Agent Team（团队模式 + Swarm Skill）为主编排 | WorkSwarm 原生能力，任务板可视，评委看得到协作过程 | SwarmFlow 脚本编排（确定性更强，但在 WorkSwarm 中的呈现与人工节点交互需实测；留作 ORC-T1 冒烟后的备选） |
| D6 | 人工裁决通过 `ask` 权限工具落地 | 用运行时权限机制保证“裁决来自人”，不依赖智能体自觉 | 智能体转述后直接写库 |
| D7 | 同一套智能体定义跑两个运行时 | 演示用 WorkSwarm，回归评测用 SDK 无界面运行，指标可信 | 只在 WorkSwarm 中手工测试 |

## 7. 非功能目标

| 指标 | 目标 |
|---|---|
| 单笔耗时（dev 集均值） | ≤ 10 分钟 |
| 单笔 token | ≤ 600k（录入约 50%，审查约 35%，编排约 15%） |
| 字段录入准确率（数字件） | ≥ 97% |
| BLOCKER 误放行 | 0 |
| 结论准确率 | ≥ 90% |
| 工具调用被拒率 | ≤ 15%（过高说明提示词或 Skill 没写清） |
