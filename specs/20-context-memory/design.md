# 20 上下文与记忆 · 设计

## 1. 每个智能体的上下文组成

### 1.1 常驻部分（每轮都在）

| 层 | 内容 | 估算 token | 控制手段 |
|---|---|---|---|
| 框架团队提示 | 团队规则、任务与消息工具用法 | 3–5k | 框架内置，不可控 |
| 角色卡 | 身份、范围、白名单、骨架、边界 | 0.8–1.5k | 角色卡 ≤ 2500 字 |
| 协议 | P1–P6 | 1.2k | 只放格式，不放解释 |
| Skill 索引 | 7 个 Skill 的 name + description | 0.5k | description ≤ 80 字 |
| 工具定义 | 本角色可见工具的 schema 与描述 | 3–5k | 描述 ≤ 3 句；参数描述 ≤ 1 句 |

### 1.2 按需部分

| 内容 | 何时进入 | 大小 | 设计 |
|---|---|---|---|
| Skill 正文 | 开始任务时加载自己的 Skill | 2–3k | SKILL.md ≤ 6000 字符，长表放 references |
| Skill references | 需要对照表时 | 0.5–1k | 一表一文件 |
| 单据原文 | `doc_read` / `doc_search` | 每页 0.8–1.5k | 一次 ≤ 2 页；行号短引用 |
| 结论 | `findings_list` 紧凑行；`finding_detail` 详情 | 每行 40–80 | 列表只给短号与一句话，详情按需取 |
| 字段 | `fields_get` | 每字段 30–60 | 按 doc 或 keys 过滤 |

### 1.3 各角色的上下文预算与策略

| 角色 | 峰值上下文目标 | 主要消耗 | 策略（写进 Skill） |
|---|---|---|---|
| doc_clerk | ≤ 60k | 单据原文 | 一份单据读完、录完再读下一份；先读第 1 页分类，再用 `doc_search` 按 hints 找字段所在页，避免通读 |
| condition_analyst | ≤ 30k | 批复原文 | 只读 `conditions_candidates`，必要时补读上下文 1 页 |
| 审查员 | ≤ 40k | 结论详情与少量原文 | 不通读单据；只对异常结论 `finding_detail`（自带上下 2 行），确有必要再 `doc_read` 单页 |
| chief_reviewer | ≤ 40k | 任务与消息 | 只用 `case_overview`、`findings_list`；回答“为什么”时取单条 `finding_detail` |

### 1.4 压缩与恢复

- 框架上下文压缩（WorkSwarm `context_engine.enabled=true`、`max_tokens=100000` 默认值；SDK 用 `DeepAgentSpec.context_engine_config` 默认值）负责在超限时压缩历史。
- **状态不依赖对话历史**：字段、条件、结论、说明、裁决都在 MCP 案件状态中。每个 Skill 的第 1 节都写：“如果你不确定进度（例如上下文被压缩），先调 `case_overview` / `findings_list(owner=<自己>)` 恢复”。
- 工具返回的引用都是短号（D03、L2.14、F7a2），压缩后仍可直接用于下一次调用。

## 2. 记忆

| 记忆 | 类型 | 载体 | 写入 | 读取 | 生命周期 |
|---|---|---|---|---|---|
| 案件工作记忆 | 共享黑板 | MCP 状态库（字段、条件、结论、说明、待办） | 各成员经工具 | 各成员经工具 | 案件存续期 |
| 审核口径 | 规则型长期记忆 | `policy` 表（JSON DSL） | 人工裁决 → 提案 → 人工批准 | 工具在产出结论后自动叠加；`policy_search` 可查 | 版本化，退役后保留 |
| 方法经验 | 程序型长期记忆 | 各 Skill 的 `evolutions.json` | openJiuwen Skill 自演进，人工批准 | 加载 Skill 时框架注入 | 随仓库版本 |
| 发票登记簿 | 事实型长期记忆 | `invoice_registry` 表 | `report_finalize` | 规则 C-USE-006 | 永久 |
| 轨迹 | 观测数据 | `tool_call` 表、运行轨迹 JSONL | 自动 | 评测与人工复盘，不回灌给智能体 | 按评测保留 |

不使用团队记忆（TEAM_MEMORY.md）：团队按案件临时组建（`TEMPORARY`），跨案件需要沉淀的东西必须可审计、可回滚，因此只走口径与 Skill 经验两条受控通道。

## 3. 审核口径（Policy）

### 3.1 DSL（代码已给出：`schemas/policy.py`）

```json
{"policy_id": "P-0001", "check_id": "C-USE-002", "title": "钢材类发票品名与钢材标的、原材料采购用途视为匹配",
 "when": {"all": [
   {"path": "invoices[*].items[*].name.value", "op": "contains_any", "value": ["热轧", "冷轧", "螺纹钢", "型钢", "镀锌"]},
   {"path": "trade_contracts[*].subject.value", "op": "contains", "value": "钢材"},
   {"path": "loan_contracts[*].purpose.value", "op": "contains", "value": "原材料"}]},
 "effect": "pass", "rationale": "热轧/冷轧板卷属于钢材类原材料，与钢材采购及原材料采购用途一致",
 "source_decision_ids": ["d1"], "status": "ACTIVE", "approved_by": "审核员"}
```

### 3.2 求值 `policy/evaluator.py`
```python
def resolve(facts_json: dict, path: str) -> list[Any]          # [*] 展开为列表；路径不存在返回 []
def eval_predicate(p: Predicate, facts_json: dict) -> bool     # 任一解析值满足即为真
def matches(when: PolicyWhen, facts_json: dict) -> bool        # all 全真 且 （any 为空 或 任一为真）
```
运算：eq、ne、in、not_in、contains、contains_any、regex（≤100 字符、拒绝嵌套量词、fullmatch）、lte、gte、between、exists、not_exists。字符串先 NFKC；Decimal 与日期先转换再比较。禁止 eval/exec。

### 3.3 叠加 `policy/apply.py`
```python
def apply(findings: list[Finding], facts: CaseFacts, active: list[Policy], specs: dict[str, CheckSpec]) -> list[Finding]:
    """对每条 finding：取该 check_id 的 ACTIVE 口径中 when 成立的那些
    - 0 条：原样返回
    - effect 互相冲突：返回 needs_human 新结论，message“口径冲突：P-a 与 P-b”
    - 放宽方向（fail/needs_human → warn/pass）且 specs[check].policy_eligible=False：忽略该口径并记录告警
    - 否则：新建 Finding(status=effect, producer=policy:<id>, supersedes=原 id, policy_refs=[id], message="依据审核口径 <id>：…")
    写 policy_hit。"""
```

### 3.4 提案 `policy/proposer.py`
```python
async def propose(decision: HumanDecision, finding: Finding, facts: CaseFacts) -> PolicyDraft:
    """1. 路径白名单：policy/paths.py::allowed_paths() 从 CaseFacts JSON Schema 生成（约 120 条）
    2. 只把该检查项 needs 涉及的路径及其当前值、审核员理由、结论 message 交给模型
    3. 模型输出 PolicyWhen JSON + title + rationale（JSON Schema 约束）
    4. 校验：路径都在白名单；谓词 ≥ 2；必须同时约束被比对的两侧（按 checks.md 中每个语义检查项的“两侧”定义）
    5. 干跑：在 dev 历史案件的当前结论上运行 apply，列出将改变的结论（案件、检查项、旧状态 → 新状态）
    6. 保存为 PROPOSED，返回草案 + 干跑结果"""
```
提示词：`policy/prompts/propose.md`，要求“条件尽量窄：只覆盖审核员裁决所描述的情形，不要泛化到同类以外”。

### 3.5 生命周期
`PROPOSED → ACTIVE`（`policy_activate`，ask 权限）→ 修改即新版本、旧版本 `RETIRED`。
`policy_hit` 记录每次命中，供评测统计“口径命中次数”和“口径误放行”。

## 4. Skill 经验（openJiuwen Skill 自演进）

- 运行时配置开启：WorkSwarm `config.yaml` 中 `react.evolution.skill_evolution: true`、`react.evolution.auto_save: false`（不同版本键名可能为 `evolution.auto_scan`/`evolution.skill_create`，以 ORC-T1 冒烟实测为准）。
- 触发：主审在团队任务完成后自检；或复核失败归因为 Skill 缺陷。
- 人工批准后经验写入 `skills/<name>/evolutions.json`，下次加载生效。
- 回写仓库：`make pull-evolutions`（40-skills SKL-T5）。
- 与口径的区别：经验只影响“怎么查、怎么写”，不改变任何结论；结论层面的“同类照此处理”只能走口径。

## 5. 演进演示与评测（evolution 集）

| 序号 | 场景 | 期望 |
|---|---|---|
| E1 | 发票品名“热轧卷板”，标的“钢材”，用途“原材料采购”，判定器置信度不足 | C-USE-002 → needs_human；审核员改判通过并沉淀 → P-0001 生效 |
| E2 | 品名“冷轧板”，同上 | 命中 P-0001，自动通过，不问人 |
| E3 | 同类，不同供应商 | 同 E2 |
| E4 | 经营范围只有“金属材料销售”，标的“钢材” | C-USE-005 → needs_human；改判通过并沉淀 → P-0002 |
| E5 | **陷阱**：品名“热轧卷板”，但交易标的为“生产设备” | P-0001 不命中（标的条件不满足），结论保持不符 |
| E6 | E2 + E4 的组合 | 两条口径同时命中，零人工 |

指标：每笔待人工项数（E1→E6 递减）、口径误放行（E5 必须为 0）、口径命中次数。
