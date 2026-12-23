# 02 数据契约

代码即契约：`src/loanreview/schemas/`。本文件解释语义与不变量；字段以代码为准。
**改契约的顺序**：先改本文件 → 再改 `schemas/` → 再改测试 → 最后改用到它的模块。

## 2.1 对象一览

2026-10-22 审阅修订：Finding 新增 `subject_key`，当前结论按 `(case_id, check_id, subject_key)` 取链头。
CaseFacts 新增支付门槛/发票缓交配置快照；补齐产品、主体、收款账户及发票合同关联字段。
营业执照长期有效必须使用带证据的 `valid_indefinitely`，不能用空日期推断。
金额类型校验量化到分；签署合同查询不再回退审批版。
复合抽取字段使用标量路径（如 `items.0.name`、`key_clauses.第一条`），由组装层归并。
意见书在检查集为空或缺检查项时必须转人工；可复现排除审计 UUID 和生成时间。

| 对象 | 文件 | 产生者 | 消费者 | 说明 |
|---|---|---|---|---|
| `Document` | `document.py` | ingest | 全部 | 一份单据。`doc_id = f"{case_id}:{sha256[:12]}"` |
| `TextBlock` | `document.py` | parsing | extraction、前端高亮 | 带坐标的词/行 |
| `ExtractedField` | `document.py` | extraction | facts 组装 | 单个字段，`field_key` 必须在 `extraction/specs/<doc_type>.yaml` 中声明 |
| `Fact[T]` | `common.py` | facts 组装 | rules | 带证据的值 |
| `*Facts` / `CaseFacts` | `facts.py` | facts 组装 | rules、semantic、policy | 规则引擎唯一输入 |
| `ApprovalCondition` | `facts.py` | 批复条件解析员（经 MCP 工具写入） | C-APR-002、材料清单 | 批复条件的结构化表示 |
| `CheckSpec` | `finding.py` | `@register_check` | MCP、意见书、文档 | 检查项元数据 |
| `Finding` | `finding.py` | rules / semantic / policy / agent / human | 意见书、前端、评测 | 检查结论，**只追加** |
| `HumanDecision` | `finding.py` | 工作台 | policy 提案、蜂群 | 人工裁决，必须有理由 |
| `Policy` | `policy.py` | 提案（agent 或人）→ 审核员批准 | rules 后处理 | 审核口径 |
| `ReviewReport` | `report.py` | report 渲染 | 前端、导出 | 意见书 |
| `GroundTruth` | `report.py` | datagen | evals | 标准答案 |

## 2.2 不变量（违反即 bug，测试必须覆盖）

1. **证据**：`Finding.status ∈ {FAIL, WARN}` 时，`evidence` 非空，或 `expected` 非空（缺件类问题用 `expected="应提供：xxx"`）。
2. **坐标**：`BBox` 单位 pt、左上原点；`Evidence.page ≥ 1`。parsing 层若拿到左下原点坐标（如 pdfminer 原生 y），必须在 `parsing/coords.py` 统一转换。
3. **金额**：`Decimal`，`quantize(Decimal("0.01"))`；中文大写金额由 `normalizers.cn_amount_to_decimal` 转换；大小写金额不一致时以大写为准并产生 `extraction_conflict` 标记（写入 `ExtractedField.raw_text`，置信度降为 0.5）。
4. **名称**：机构名比较前过 `normalize_org_name`：去空白、全角转半角、“（”“(”统一、去掉“有限责任公司/有限公司”之外的后缀噪声。**不做模糊匹配**；模糊相似的名称交给 semantic 层，置信度低于阈值即 `NEEDS_HUMAN`。
5. **只追加**：`Finding` 不 update。改判 = 新建一条 `Finding(supersedes=<旧 id>)`。查询“当前结论”时取每个 `check_id` 未被 supersede 的最新一条。
6. **结论推导**：意见书结论只能来自 `derive_verdict()`。蜂群主审可以写 `summary`，不能写 `verdict`。
7. **口径安全**：`CheckSpec.severity == BLOCKER` 的检查项 `policy_eligible` 必须为 `False`（模型校验器强制）。`Policy.effect` 为放宽方向（FAIL→WARN/PASS）时，目标检查项必须 `policy_eligible=True`（`policy/store.py::activate` 校验）。
8. **基准日**：所有“是否过期/是否在有效期内”的判断用 `CaseFacts.review_date`，禁止 `date.today()`。

## 2.3 存储表（`store/models.py`，SQLModel）

| 表 | 主键 | 关键列 | 说明 |
|---|---|---|---|
| `case` | case_id | status, review_date, orchestration, created_at | 状态迁移见 01 架构 1.5 |
| `document` | doc_id | case_id, doc_type, sha256, pages, version_label | |
| `text_block` | block_id | doc_id, page, x0,y0,x1,y1, text | 可选；也可缓存为 `data/<case>/blocks/<doc>.jsonl` |
| `extracted_field` | (doc_id, field_key) | value_json, confidence, extractor, evidence_json | |
| `extraction_cache` | (sha256, doc_type, spec_version, model) | fields_json | LLM 抽取缓存，保证可复现 |
| `approval_condition` | cond_id | case_id, category, bound_check_id, evidence_json | |
| `finding` | finding_id | case_id, check_id, status, severity, producer_json, supersedes, created_at | 只追加 |
| `human_decision` | decision_id | case_id, finding_id, reviewer, action, comment, promote_to_policy | |
| `policy` | (policy_id, version) | check_id, status, when_json, effect, approved_by | 新版本 = 新行 |
| `policy_hit` | id | policy_id, case_id, finding_id | 命中记录，统计口径效果 |
| `invoice_registry` | invoice_no | case_id, amount_with_tax | 案件定稿时写入 |
| `run` | run_id | case_id, mode, started_at, ended_at, tokens_in, tokens_out, error | 每次审核运行 |
| `team_event` | id | run_id, ts, member, kind, payload_json | 蜂群事件流水，供回放与 SSE |

## 2.4 字段规格文件（抽取契约）

每种单据一个 YAML：`src/loanreview/extraction/specs/<doc_type>.yaml`。示例：

```yaml
doc_type: loan_contract
version: 1
fields:
  - key: contract_no
    type: str
    required: true
    hints: ["合同编号", "编号："]
    pattern: "^[A-Z0-9\\-]{6,32}$"
  - key: amount
    type: decimal
    required: true
    hints: ["借款金额", "人民币（大写）", "小写"]
    normalizer: cn_amount
  - key: rate
    type: decimal
    required: true
    hints: ["年利率", "执行利率"]
    unit: percent
  - key: signed_date
    type: date
    required: true
    hints: ["签订日期", "签署日期"]
  - key: key_clauses
    type: clause_map          # 条款编号 -> 文本，供版本比对
    required: false
    clause_pattern: "^第[一二三四五六七八九十百]+条"
```

> 你提供的脱敏表头（每类单据的字段名）落到这里：表头 → `key`（英文 snake_case）+ `hints`（中文原名及同义词）。
> 映射表放 `extraction/specs/_header_map.csv`，列：`doc_type, header_cn, key, type`。

## 2.5 MCP 线上的序列化

- MCP 工具入参出参一律是 `schemas/` 里模型的 `model_dump(mode="json")`。
- `Decimal` 序列化为字符串，`date` 为 ISO 字符串。
- 返回列表时附 `count` 字段，超过 50 条分页（`cursor`）。

## 2.6 本地存储映射与人工队列

本轮把Document/TextBlock/ExtractedField按单据快照存储，CaseFacts含批复条件完整快照，抽取缓存使用内容寻址文件；没有声称实现全部独立规范表。
`human_queue`独立记录BLOCKER失败的人工升级，升级不把FAIL改为NEEDS_HUMAN；`derive_verdict(..., unresolved_escalations=True)`仍禁止建议放款。
`policy_refs`格式为`P-0001@1`；审批/退役请求必须携带`expected_version`，服务端拒绝过期版本。
人工REQUEST_DOCS结果的`expected`保存明确补件要求，并进入意见书`missing_docs`。

## 2026-10-23 实现补充

`TextBlock.confidence`为0–1且默认1，OCR行取最弱词置信度；`ExtractedField`继承真实证据置信度。模型关系输出不属于审核Finding契约，需服务器验证全部引用后才转成Finding。
`HealthResponse.capability_notes`解释配置/可用性；`Skill`新增role/label；`SkillDetail`返回已安装角色规范原文与文件清单，entries为真实演进条目数量（当前0）。
蜂群每次运行持有独立grant，绑定case/actor/run并只在主库保存令牌哈希；暂存库不包含其他案件或未冻结口径。完成时逐检查与逐subject验证覆盖，原子吸收结论链、人工队列、已验证条件和摘要。

### 方法经验与运行快照

`schemas/skill_experience.py` 定义 `SkillExperience`：id、五角色skill_id、source（sdk/human_decision）、run_id、case_id、decision_id、context、change、score、status、version、actor、reason、created_at、updated_at。change仅允许方法/表述建议追加到experience_notes，不允许替换或删除基线规范。score只是来源评分，不能代替审批。

状态为 proposed → active/rejected、active → retired、retired → active。每次动作追加完整新版本；审批者和理由必填，旧version或非法状态返回409。`skill_experiences`以(id,version)为联合主键，禁止UPDATE/DELETE；原草案与全部审批历史始终可追溯。

`SkillExperienceSnapshot`保存run_id/case_id/created_at/content_hash/items。`begin_run`同一事务创建快照，只保存当时active内容；模型只能按run_id读该快照，不从运行期间变化的现行表加载。没有快照的旧运行不会回退当前经验。快照独立表避免修改旧RunRow结构。

HTTP接口：GET `/api/skill-experiences`（可按skill_id/status过滤）、`/{id}`、`/{id}/history`；GET `/api/skill-experiences/decision-sources`查真实人工裁决；POST `/from-decision`仅收decision_id/skill_id/change；POST `/{id}/{approve|reject|retire|activate}`收reviewer/reason/expected_version。GET `/api/runs/{run_id}/skill-experiences`读取冻结快照。没有公开SDK草案写入或MCP审批接口。
