# 40 Skill · 设计

## 1. 提示词、Skill、工具各管什么

| 放哪里 | 内容 | 变化频率 | 例 |
|---|---|---|---|
| 角色卡（系统提示词） | 身份、负责范围、工具白名单、步骤骨架、边界、停止条件 | 很少变 | “你不能把结论改为通过” |
| Skill（按需加载） | 方法与细则：顺序、判断要点、对照表、示例、说明写法 | 随评测迭代 | “名称不同但账号一致，多半是录入错误” |
| 工具（代码） | 能力与约束：计算、校验、权限、阈值 | 随需求变 | 语义判定阈值 0.85、原文佐证规则 |

判断一条内容放哪：违反了会出事故的 → 工具；描述“我是谁”的 → 角色卡；描述“怎么做好”的 → Skill。

## 2. 目录与文件

```
skills/
  lr-chief/SKILL.md
  lr-doc-clerk/SKILL.md, references/doc-types.md
  lr-condition/SKILL.md, references/categories.md
  lr-completeness/SKILL.md
  lr-contract/SKILL.md
  lr-payment/SKILL.md, references/item-categories.md
  loan-disbursement-review/
    SKILL.md            kind: team-skill；roles 段由脚本生成
    roles/<id>.md       由脚本生成（5 节）
    workflow.md         手写
    bind.md             手写
    dependencies.yaml   手写
    references/protocol.md   由脚本从 agents/protocol.md 复制
    examples/           一笔样例的输入与期望输出
```

## 3. 角色 Skill 的固定结构

```markdown
---
name: lr-<role>
description: <一句话：做什么、什么时候用>（这句话决定模型何时加载，写清触发场景）
version: x.y.z
tags: [loan-review, <role>]
allowed_tools: [...]
---
# <标题>
## 1. 运行顺序          调用哪些工具、以什么顺序
## 2. 判断要点          逐个检查项 / 逐类单据的要点
## 3. 示例              至少一个完整调用示例或说明范文
## 4. 说明的写法        模板句
## 变更记录
```

六个 Skill 的内容已给出初版（见仓库 `skills/`），各自覆盖：

| Skill | 核心内容 | references |
|---|---|---|
| lr-chief | 6 任务的完整 create_task JSON（含复核配置）、等待期处理、待裁决清单范例、裁决映射、口径流程、摘要范文 | — |
| lr-doc-clerk | 分类对照、录入顺序、各类型值的写法、引用写法、被拒收处理表、扫描件核对、补录请求处理 | doc-types.md |
| lr-condition | 拆解规则、类别表、检查项对应表、完整示例、G1 调查要点 | categories.md |
| lr-completeness | 依据写法、“分错类”排查流程与搜索词表、缺件说明模板、有效性要点 | — |
| lr-contract | 运行顺序、录入错误判断、版本差异实质性对照、签章与日期说明 | — |
| lr-payment | 运行顺序、各检查项调查要点、写给挑战者的依据 | item-categories.md |

## 4. 加载机制

- WorkSwarm：Skill 放在 `~/.jiuwenswarm/agent/workspace/skills/`，团队模式共用；模型根据 description 自动加载，角色卡中也写明“开始前加载 Skill lr-xxx”。
- 成员可见范围：团队与成员工作区的 `skills-visibility.json`（allow / deny）。我们为每个成员只放行自己的 `lr-*` 与团队技能包，避免误加载他人细则：

```json
{"allow": ["lr-payment", "loan-disbursement-review"], "deny": []}
```

  WorkSwarm 中由主审在组建团队后设置（`skills.visibility.set`）；若该接口在桌面端不可用，则保持全部可见（角色卡已指定加载哪个）。ORC-T1 冒烟时确认。
- SDK：`harness/skills_install.py::install(team_name)` 复制到 `$OPENJIUWEN_HOME/.agent_teams/<team>/team-workspace/skills/`，并写各成员工作区的 `skills-visibility.json`。

## 5. 生成脚本 `scripts/build_swarm_skill.py`

```python
def build(roles_dir: Path, protocol: Path, out: Path) -> None:
    """1. 读取 agents/roles/*.md（harness.roles.load_all）
    2. 为每个角色写 out/roles/<id>.md：
       ## Identity               ← 身份 + 负责的检查项
       ## Success Criteria       ← 目标与成功标准 / 停止条件
       ## Boundary               ← 边界 + 工具白名单
       ## Output Schema          ← protocol.md 中该角色适用的 P2 格式
       ## Inline Persona for Teammate ← 角色卡正文全文
    3. 重写 out/SKILL.md 的 roles 段（id、purpose=身份首句、skills、tools）
    4. 复制 protocol.md 到 out/references/protocol.md"""
```

`make check-skill` = 运行脚本到临时目录并与仓库比对；再按规范校验结构（每个角色 5 节、workflow 三节、bind 三节、dependencies 两段）。

## 6. 版本与演进

- 版本号：改示例或措辞 → patch；增删判断要点 → minor；改运行顺序 → major。
- 自演进经验文件 `evolutions.json` 由框架维护（字段：skill_id、version、entries[id, source, context, change{section, action, content, target}, applied, score]），我们只做回写与审阅。
- `make pull-evolutions`：从运行时 skills 目录把 `evolutions.json` 复制回仓库，生成 diff 摘要供人工审阅后提交。
- 经验积累到一定量后用 `/evolve_rebuild` 合入 SKILL.md 正文，并在变更记录中写明。
