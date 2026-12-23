# 06 审核口径沉淀与自演进

两条演进回路，分工明确：

| 回路 | 载体 | 生效方式 | 作用 |
|---|---|---|---|
| A 口径回路（主） | `policy` 表里的 JSON DSL | 规则引擎在结论产出后**确定性叠加** | 让“同类问题第二次不再问人”成为可复现、可回滚、可审计的事实 |
| B Skill 回路（辅） | `skill_experiences` 追加版本表 | 新运行启动时冻结已批准的方法建议，供角色上下文只读使用 | 改善调查方法与说明写法，不改变规则或结论 |

口径回路决定**结论**，Skill 回路只影响**过程与表述**。演示与评测以口径回路为准。

## 6.1 口径回路

```mermaid
sequenceDiagram
  participant O as 审核员
  participant W as 工作台/API
  participant P as policy.proposer（LLM）
  participant E as 规则引擎
  O->>W: 裁决 OVERRIDE_PASS，勾选“沉淀为口径”，写理由
  W->>P: decision + finding + 相关事实快照
  P-->>W: PolicyWhen 草案（PROPOSED）
  W->>E: 干跑：在 dev 历史案件上预览命中与结论变化
  W-->>O: 展示草案（自然语言 + 条件）与干跑结果
  O->>W: 编辑条件后批准
  W->>E: 口径 ACTIVE（version=1）
  Note over E: 之后每次 rules_run / semantic_judge 都叠加 ACTIVE 口径
```

### 提案生成（`policy/proposer.py`）
- 输入：`HumanDecision`、被裁决的 `Finding`、该检查项读取的事实字段当前值。
- 字段路径白名单：由 `CaseFacts.model_json_schema()` 自动生成（如 `invoices[*].items[*].name.value`、`loan_contracts[*].purpose.value`），提案只能用白名单路径。
- 输出约束：至少 2 个谓词，且必须同时约束“被比对的两边”（例如品名 + 用途），防止口径过度泛化。
- 校验失败重试 2 次，仍失败则只保存为“待人工编写”的空草案。

### 求值（`policy/evaluator.py`）
- `[*]`：列表中任一元素满足即为真。路径不存在 → 谓词为假。
- 类型：`Decimal`、`date` 按 ISO 字符串比较前先转换；`contains`/`contains_any` 对字符串先做 NFKC 归一化。
- `regex`：模式长度 ≤ 100，拒绝嵌套量词；用 `re.fullmatch`。
- 禁止 `eval`/`exec`；求值器是纯函数，100% 单测覆盖（hypothesis 生成随机路径与值）。

### 叠加（`policy/apply.py`）
1. 只对 `CheckSpec.policy_eligible=True` 的检查项做放宽（fail → warn/pass）；收紧（pass → warn/fail）对所有检查项都允许。
2. 同一检查项有多条口径命中且 effect 冲突 → 不叠加，结论改为 needs_human，说明“口径冲突：P-xxxx 与 P-yyyy”。
3. 命中后新建 Finding：`producer.kind="policy"`、`producer.name=<policy_id>`、`supersedes=<原 finding>`、`policy_refs=[policy_id]`，message 前缀“依据审核口径 P-xxxx：”。
4. 写 `policy_hit` 记录，`hit_count += 1`。

### 生命周期
- `PROPOSED → ACTIVE`：必须由审核员在工作台批准；批准时校验 effect 方向与 `policy_eligible`。
- 修改 = 新版本（version+1），旧版本自动 `RETIRED`。
- `RETIRED` 后不再叠加；历史 Finding 保留引用。

## 6.2 Skill 回路

- 角色规范位于 `skills/lr-conditions/`、`lr-completeness/`、`lr-contract/`、`lr-payment/`、`lr-chief/`，基线文件不由经验更新流程改写。
- 默认没有经验条目。真实 SDK 回调只能向内部 `Repository.propose_skill_experience` 提交草案，必须引用仍在运行或已正常完成的真实 swarm run；失败、回退或未知来源拒绝。真实模型未配置时不宣称已产生自动经验。
- HTTP 工作台可从已有人工裁决起草方法建议；来源 run/case/decision 由服务端反查。公开请求不能自填 SDK 来源。
- `change` 只接受 `section=method|wording`、`action=append`、`target=experience_notes`；禁止 replace/delete、修改规范、规则或可执行文件。SDK 的 `auto_save` 必须关闭，不把运行目录中的经验文件写回 `skills/`。
- 人工通过 HTTP 工作台批准、拒绝、停用或重新批准，必须填写审核员、说明及 `expected_version`。每次变更追加版本，原始草案永久保留；并发/重复审批返回 409。审批不修改任何审核事实、规则结论或口径。
- `begin_run` 与 `skill_experience_snapshots` 在同一事务内冻结当时 active 条目的完整内容、版本和 SHA256；当前运行不会收到后续审批变化。下一运行仅加载批准内容。每角色上限 20 条、16000 字符，超限审批拒绝，不静默截断。
- 审计表和快照表禁止 UPDATE/DELETE；仅可读取审批历史。审批接口不暴露给 MCP 或模型。SDK 自动生成与注入由单独集成验证，本地审批存储不依赖模型。

## 6.3 演示与评测设计（evolution 数据集）

`data/evolution/` 6 笔业务，按顺序运行：

| 序号 | 场景 | 期望 |
|---|---|---|
| E1 | 发票品名“热轧卷板”，交易标的“钢材”，贷款用途“原材料采购”；语义判断置信度不足 | C-USE-002 → needs_human；审核员改判通过并沉淀口径 P-0001 |
| E2 | 同类：品名“冷轧板”，标的“钢材”，用途“原材料采购” | 命中 P-0001，自动通过，不再问人 |
| E3 | 同类，不同供应商 | 同 E2 |
| E4 | 收款方经营范围不含“钢材销售”，但含“金属材料销售” | C-USE-005 → needs_human；审核员改判并沉淀 P-0002 |
| E5 | **陷阱**：品名“热轧卷板”，但交易标的是“生产设备” | P-0001 不应命中（条件要求标的也是钢材类），保持 fail |
| E6 | E2 与 E4 的组合 | 两条口径同时命中，零人工 |

指标：每笔待人工项数（E1→E6 应递减）、口径误放行数（E5 必须为 0）、口径命中次数。演示视频的“自进化”段落就用这条曲线。

## 6.4 本地首版口径边界（2026-10-22）

已实现纯函数 DSL 求值、激活校验、逐发现叠加以及无模型的精确条件提案：

- `policy.evaluator.evaluate(when, ctx)`：路径由 `CaseFacts` JSON Schema 白名单产生，金额和日期按类型比较。
  多个 `all` 谓词的 `[*]` 必须绑定到同一个列表元素，不能由不同发票/品名拼成一次命中。
- `policy.apply.apply_policies(finding, ctx, policies, spec)`：返回原 Finding 和可选的新版本；按发现证据、
  `subject_key` 限定合同/发票/品名范围。保存时必须同时保留原结果及叠加版本；`policy_refs` 记录 `P-0001@1`。
- `policy.store.validate_activation(policy, spec)`：纯校验。持久化、审核员身份、版本退休与命中计数由仓储负责。
  BLOCKER 或其他不可放宽项不能激活 PASS 口径；WARN 口径对这些项仅能将原 PASS 收紧为 WARN，
  不能降低 FAIL 或待人工状态。放宽条件用 `all`，至少约束两侧实际业务值；
  C-USE-002 同时约束发票品名、交易标的和贷款用途，禁止用置信度/单据元数据代替比较字段。
- 正则采用受限安全子集：模式不超过 100 字，不允许分组、择一、反向引用或多个量词；输入上限 2000 字，
  用 `fullmatch`。不在子集内的模式直接拒绝，不执行潜在高耗时表达式。
- `policy.proposer.propose_from_decision(decision, finding, facts, policy_id)` 只在人工 `OVERRIDE_PASS` 后，
  对 C-USE-001/002/005 创建两侧（或三侧）原文精确匹配的 PROPOSED 草案；须再由审核员激活。
  无法安全定位比较字段时返回空，由人工编写。未接入模型，不自动泛化“热轧”到“冷轧”。
- 口径冲突保留原结论并追加 NEEDS_HUMAN；旧版及退休口径不得用于新运行。Skill 自演进、语义模型提案、
  E1–E6 全部零人工目标仍属于后续模型集成与验证范围。

放宽叠加还要求参与谓词的原始 `Fact` 有证据且置信度不低于 0.85；低置信度抽取不能被口径自动变成通过。
语义关系的不确定与原文字段的不确定分开处理：可靠原文、低语义置信度可由已批准的精确口径解决，
不可靠原文字段仍需人工核对。

## 2026-10-23 E1–E6与方法库修订

E1–E6已通过实际材料、Repository、口径版本与命中链运行。P1人工编辑扩展至热轧/冷轧后批准，P2按精确双边范围批准，E5陷阱不命中。基线/审批政策后/明确模拟人审后分别记录61/57/54条总人工、7/3/0条语义人工；54个签章待办保持不变。说明及报告见13章，不能把最后一步模拟人审贡献算成自动政策收益。

五个角色目录已补齐，条件角色使用`lr-conditions/`。方法库展示真实规范全文，本地经验从空表开始。T-S04后端现有草案、人工审批、拒绝、停用、历史和运行冻结快照；使用真实人工裁决来源的集成测试通过。真实SDK生成仍需独立启用与验证，不用手写数据伪装SDK学习成果；本轮未调用真实模型。
