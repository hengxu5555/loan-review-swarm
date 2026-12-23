# 10 智能体 · 设计

## 1. 角色卡是什么

`agents/roles/<id>.md` = 一个智能体的完整定义：YAML 头（运行参数）+ Markdown 正文（系统提示词）。
两个运行时都从这里读取，不允许在别处另写一份提示词。

```yaml
---
id: payment_reviewer          # 角色 id，也是工具调用的 actor
display_name: 用途与受托支付审查员
role_type: teammate           # leader | teammate
model: main                   # 运行时配置中的模型别名：main / reader
max_iterations: 40
tools: [case_overview, doc_read, ...]   # 本角色可见的 MCP 工具（裸名）；SDK 角色端点、Swarm Skill roles、服务端一致性测试都读它
skills: [lr-payment]          # 挂载的角色 Skill
---
```

正文固定章节（顺序不变）：身份 → 负责的检查项 / 目标与成功标准 → 工具（白名单，含 actor 填写）→ 工作步骤（骨架，指向 Skill）→ 边界 → 停止条件。

**写法约定**
- 身份段两三句：我是谁、我对什么负责、我不做什么。
- 工作步骤只写骨架和顺序，具体判断要点、示例、说明写法放进 Skill（细则会演进，身份不会）。
- 所有格式都引用 `agents/protocol.md`，不在角色卡里重复定义。
- 禁止在角色卡里写业务规则阈值（比如“金额误差 1 元以内算一致”）；阈值在工具里。

## 2. 六个智能体

| id | 模型别名 | 迭代上限 | Skill | MCP 工具数（另加团队工具） | 读单据 | 典型 token（dev 均值估算，评测后回填实测） |
|---|---|---|---|---|---|---|
| chief_reviewer | main | 60 | lr-chief | 13 | 否 | 60k |
| doc_clerk | reader | 80 | lr-doc-clerk | 8 | 全部 | 250k |
| condition_analyst | main | 30 | lr-condition | 13 | 批复 | 40k |
| completeness_reviewer | main | 40 | lr-completeness | 11 | 按需 | 30k |
| contract_reviewer | main | 40 | lr-contract | 13 | 按需 | 60k |
| payment_reviewer | main | 40 | lr-payment | 12 | 按需 | 70k |

模型别名在运行时配置中映射到具体模型：
- `main`：推理与工具调用能力强的模型（主审、解析员、审查员）。
- `reader`：长上下文、成本低、工具调用稳定的模型（录入员读得多、判断少）。
- 工具内另有两个模型，不属于智能体：`judge`（语义判定，温度 0）、`vlm`（扫描页转写、签章复核）。

## 3. 提示词的组装（每个智能体实际看到的系统提示词）

| 层 | 内容 | 来源 | WorkSwarm | SDK 评测 |
|---|---|---|---|---|
| 1 | 框架团队提示（团队协作规则、任务工具用法） | openJiuwen 内置 | 自动 | 自动 |
| 2 | 角色卡正文 | `agents/roles/<id>.md` | 经 Swarm Skill `roles/<id>.md` 注入 | `TeamMemberSpec.prompt` / `LeaderSpec.prompt` |
| 3 | 协议 | `agents/protocol.md` | 作为 Swarm Skill 的 `references/protocol.md`，角色卡要求开始前读取 | 拼接在角色卡之后 |
| 4 | Skill 索引（名称 + 描述） | `skills/*/SKILL.md` frontmatter | SkillUseRail 自动 | `core.skill_use` 轨道，`enabled_skills` 只含本角色 Skill |
| 5 | Skill 正文 | 按需加载 | 智能体决定加载 | 同左 |

在 SDK 中，`harness/roles.py::load_role(id) -> RoleCard` 解析 YAML 头与正文；`build_prompt(card) = card.body + "\n\n" + protocol_md`。

## 4. 角色卡 → Swarm Skill 的转换

Swarm Skill 规范要求每个角色文件有 5 节：Identity / Success Criteria / Boundary / Output Schema / Inline Persona for Teammate。
`scripts/build_swarm_skill.py` 按下表从角色卡生成 `skills/loan-disbursement-review/roles/<id>.md`：

| Swarm Skill 节 | 取自角色卡 |
|---|---|
| Identity | “身份” + “负责的检查项” |
| Success Criteria | “目标与成功标准”（审查员没有该节时取“停止条件”） |
| Boundary | “边界” + 工具白名单 |
| Output Schema | `agents/protocol.md` 中对应的 P2 格式 |
| Inline Persona for Teammate | 角色卡全文（作为该成员的系统提示词） |

同时生成 `SKILL.md` 中的 `roles:` 列表（id、purpose、skills、tools）。CI 检查生成结果与仓库中的文件一致（`make check-skill`）。

## 5. 协议的执行方式

`agents/protocol.md` 的格式靠三处保障：
1. 角色卡中引用（模型照写）；
2. Skill 中给出完整示例；
3. 评测器 `evals/graders/protocol.py` 用正则校验 P1/P2/P3/P5 格式，不合格计入“协议违规”指标。

## 6. 单智能体评测夹具

每个智能体都能被单独评测：预置案件状态，只启动该智能体（leader 由脚本代替发任务卡），检查其产出。

| 智能体 | 预置状态 | 发给它的任务卡 | 检查 |
|---|---|---|---|
| doc_clerk | 仅立案 | docs | 分类与字段准确率、拒收后修正率、违规调用 |
| condition_analyst | 字段按真值预置 | cond / cond_close | 条件召回与分类、G1 结论 |
| completeness_reviewer | 字段与条件按真值预置 | completeness | G2 结论、说明覆盖率、是否做了 doc_search |
| contract_reviewer | 字段按真值预置，可注入一个录入错误 | contract | G3 结论、发现录入错误并发起补录 |
| payment_reviewer | 字段按真值预置 | payment | G4 结论、语义通过项有依据 |
| chief_reviewer | 全部结论按真值预置，含 2 个待人工项 | “审核 <路径>”（跳过成员执行，模拟成员结果） | 任务图正确、待裁决清单格式、裁决记录次数与原话 |

预置由 `harness/seed.py::seed_case(case_dir, stage, inject=None)` 完成：直接写入 MCP 状态库（字段走 `fields_submit` 的同一校验函数，保证与真实录入一致）。
