# 30 工具 · 设计（MCP 服务 `lr`）

工具是智能体唯一的行动手段，也是全部约束的落点。本文件定义：服务结构、通用约定、25 个工具的完整契约（含模型看到的描述原文）、工具背后的能力模块。

## 1. 服务结构

```
src/loanreview/
  config.py                 Settings：LR_HOME、LLM/VLM 配置、阈值、预算
  schemas/                  契约（已给出骨架）
  store/
    db.py                   engine、init_db()、session()；SQLite WAL；写操作用 portalocker 文件锁
    models.py               表定义（第 5 节）
    repo.py                 CaseRepo / DocRepo / FieldRepo / FindingRepo / DecisionRepo / PolicyRepo / AuditRepo
  docs/
    ingest.py               case_open 的实现：复制文件、sha256、页数、文本层检测、doc 短号分配
    lines.py                PDF 文本层 → 行（行号、bbox、列分隔）
    ocr.py                  扫描页 → 行（视觉模型转写，缓存）
    reader.py               doc_read / doc_search 的分页与格式化
    seals.py                签章区检测（红章连通域 + 签字墨迹密度，可选视觉模型复核）
  fields/
    specs/<doc_type>.yaml   字段规格（见 field-specs.md）
    spec.py                 FieldSpec 模型与加载
    normalize.py            金额、大写金额、日期、利率、期限、机构名、账号归一化
    grounding.py            原文佐证校验
    assemble.py             已接受字段 → CaseFacts
  rules/                    确定性检查项（见 checks.md）
  judge/
    judge.py                语义判定器
    prompts/<check_id>.md   判定提示词
  policy/                   口径 DSL、求值、叠加、提案（见 20-context-memory）
  report/
    verdict.py              derive_verdict 包装与待补材料汇总
    render.py               Markdown + HTML 意见书
    templates/report.md.j2
  mcp_server/
    server.py               build_server(role: str | None) -> FastMCP：role=None 注册全部 25 个工具，否则只注册该角色角色卡 tools 中的工具
    app.py                  build_http_app() -> Starlette：/mcp（全部工具）+ /r/<role>/mcp（6 个角色端点），合并各子应用 lifespan
    envelope.py             统一返回包装 ok/error
    guards.py               ROLE_TOOLS（启动时从 agents/roles/*.md 头部 tools 读取）、actor 校验、职责边界、状态校验、审计装饰器
    __main__.py             --transport stdio|http --host 127.0.0.1 --port 8765
```

**两种传输**
- `stdio`（WorkSwarm）：单一服务，全部 25 个工具；角色边界靠 actor + 权限矩阵（第 4 节）。
- `http`（SDK 运行时）：`/mcp` 与 6 个角色端点 `/r/<role>/mcp`。成员只连自己的端点，只看到自己的工具；角色端点还校验 `actor == <role>`，不一致返回 E_ACTOR。一个进程内挂多个 FastMCP 子应用的做法已用 fastmcp 3.4.11 验证（`spikes/role_endpoints.py`）。

## 2. 通用约定

### 2.1 返回包装
所有工具返回 JSON 对象：

```json
{"ok": true, "data": {...}}
{"ok": false, "error": {"code": "E_UNGROUNDED", "message": "字段 amount 的值在引用行中找不到", "hint": "请引用含“人民币（大写）”或“小写”金额的行，例如 D03:L2.2"}}
```

错误不抛异常，以 `ok:false` 返回，让模型看到原因与修正提示。错误码：

| code | 含义 |
|---|---|
| E_NOT_FOUND | case / doc / finding / policy 不存在 |
| E_ACTOR | actor 不是本案团队角色，或无权执行该操作 |
| E_INVALID | 参数格式错误、枚举值非法 |
| E_UNGROUNDED | 字段值无法从引用原文推出 |
| E_CONFLICT | 与已接受值冲突（需带 `note` 说明） |
| E_STATE | 案件状态不允许该操作（例如未录入完就跑检查） |
| E_DEPENDENCY | 检查所需字段缺失（返回缺失字段清单） |
| E_LIMIT | 超过分页或数量上限 |

### 2.2 引用编号（ref）
- 单据短号：`D01`…`D99`，立案时按文件名排序分配。
- 行号：`L<页>.<行>`，行从 1 开始。完整引用 `D03:L2.14`。
- 短号设计是为了节省 token、减少模型抄错长 ID。

### 2.3 actor
所有写入类工具与 `checks_run`、`semantic_judge` 必须带 `actor`（角色 id：`chief_reviewer`、`doc_clerk`、`condition_analyst`、`completeness_reviewer`、`contract_reviewer`、`payment_reviewer`）。`guards.require_actor(tool, actor, check_ids=None)` 按第 4 节权限矩阵校验。

### 2.4 体积
单次返回 ≤ 6000 字符；列表类工具 ≤ 50 条，超过给 `next` 游标。

### 2.5 审计
`@audited` 装饰器记录：时间、工具名、actor、参数摘要（sha256）、ok/错误码、耗时。用于评测中的“轨迹指标”。

## 3. 工具契约

下列“描述”栏是模型看到的原文，必须原样写入工具 docstring。参数用 `Annotated[type, Field(description=...)]` 声明，FastMCP 自动生成 JSON Schema。

### 3.1 立案与读单据

#### `case_open`
- 描述：`立案：登记一个材料文件夹中的全部 PDF/图片，返回案件号和单据清单（短号 D01…）。同一文件夹重复立案返回同一案件号。只有主审调用。`
- 参数：`path: str`（材料文件夹绝对路径）、`review_date: str | None`（审核基准日 YYYY-MM-DD；缺省取材料包 `manifest.json` 中的值，再缺省报 E_INVALID）、`actor: str`
- 返回 data：
```json
{"case_id": "C20261120-01", "review_date": "2026-09-10",
 "docs": [{"doc": "D01", "file": "01_授信批复.pdf", "pages": 3, "text_layer": true, "title": "授信批复通知书"}],
 "total_pages": 41, "scanned_pages": 6}
```
- 实现：`docs/ingest.py::open_case(path, review_date) -> CaseOpenResult`。`title` 取第 1 页最大字号的一行。case_id = 立案日期 + 序号。
- 护栏：路径必须是目录且在 `LR_ALLOWED_ROOTS` 之内；文件 ≤ 60 个、单文件 ≤ 50MB。

#### `case_overview`
- 描述：`查看案件全貌：状态、基准日、每份单据的类型与录入进度、检查结论统计、待人工项数。任何角色在开始工作前先调用一次。`
- 参数：`case_id`
- 返回 data：
```json
{"status": "reviewing", "review_date": "2026-09-10",
 "docs": [{"doc": "D03", "file": "03_借款合同_签署版.pdf", "type": "loan_contract", "version": "signed",
           "fields": {"accepted": 12, "required_missing": ["drawdown_period_end"]}}],
 "unclassified": ["D09"],
 "checks": {"pass": 11, "fail": 3, "warn": 1, "needs_human": 2, "not_applicable": 1, "not_run": 2},
 "open_items": 5}
```

#### `doc_read`
- 描述：`按页读取单据原文，每行带行号（如 L2.14）。引用原文时使用“单据短号:行号”，例如 D03:L2.14。一次最多返回 2 页；扫描页为识别文本，可能有错字。`
- 参数：`case_id`、`doc: str`（D03）、`pages: str = "1"`（"2" 或 "2-3"，跨度 ≤ 2）
- 返回 data：`{"text": "...", "next_page": 4 | null}`，text 格式：
```
D03 03_借款合同_签署版.pdf 第2页/共6页 [文本层]
L2.1 第三条 借款金额
L2.2 人民币（大写）：伍佰万元整 | （小写）：¥5,000,000.00
L2.3 第四条 借款期限
```
- 实现：`docs/reader.py::read_pages(case_id, doc, pages) -> str`；行来自 `lines.py`（文本层）或 `ocr.py`（扫描页），缓存在 `LR_HOME/cases/<case_id>/lines/D03.p2.json`。
- 行构造规则（`lines.py::page_lines`）：pdfplumber `extract_words(use_text_flow=False, keep_blank_chars=False)`；按 `top` 聚类（容差 3pt）成行；行内按 x 排序；相邻词间距 > 12pt 插入 ` | `（保留表格列）；中文相邻字符间距 < 1.5pt 直接拼接；行 bbox 取并集。

#### `doc_search`
- 描述：`在本案全部单据中搜索关键词，返回命中行及其引用编号。用于调查时快速定位，例如搜索“收款人”“开户行”“经营范围”。`
- 参数：`case_id`、`query: str`（空格分隔多个词，任一命中）、`docs: list[str] | None`、`limit: int = 20`
- 返回 data：`{"hits": [{"ref": "D07:L1.9", "text": "收款人：星河钢材（上海）有限公司"}], "truncated": false}`
- 实现：对缓存的行做 NFKC 归一化后子串匹配。

#### `doc_classify`
- 描述：`登记某份单据的类型和版本。doc_type 必须取自枚举；合同类单据需同时给出版本（approved 审批留存版 / signed 签署版）。evidence 引用能说明类型的行（通常是标题行）。`
- 参数：`case_id`、`doc`、`doc_type: DocType`、`version: Literal["approved","signed","na"]`、`evidence: list[str]`（≥1 个 ref）、`actor`
- 护栏：仅 `doc_clerk`；evidence 必须属于该 doc；合同类（loan_contract / guarantee_contract / mortgage_contract）version 不能为 na。
- 返回 data：`{"doc": "D03", "doc_type": "loan_contract", "version": "signed", "field_spec": "fields 共 13 个，必填 10 个，用 field_spec 查看"}`

#### `seal_inspect`
- 描述：`检测单据签署页的盖章与签字情况，返回每个签章区是否有章/签字及置信度。合同类单据录入完成后调用。`
- 参数：`case_id`、`doc`、`actor`
- 返回 data：
```json
{"page": 6, "regions": [
  {"role": "borrower_seal", "label_ref": "D03:L6.8", "present": true, "confidence": 0.93},
  {"role": "legal_rep_signature", "label_ref": "D03:L6.9", "present": false, "confidence": 0.88},
  {"role": "counterparty_seal", "label_ref": "D03:L6.11", "present": true, "confidence": 0.91}]}
```
- 实现：`docs/seals.py::inspect(case_id, doc) -> SealReport`（第 6.3 节），结果写入该 doc 的 `seals.*` 字段。
- 护栏：仅 `doc_clerk`、`contract_reviewer`。

### 3.2 字段与批复条件

#### `field_spec`
- 描述：`查看某类单据需要录入的字段：键名、含义、类型、是否必填、常见写法。录入前先调用。`
- 参数：`doc_type`
- 返回 data：`{"doc_type": "loan_contract", "fields": [{"key": "amount", "label": "借款金额", "type": "amount", "required": true, "hints": ["借款金额", "人民币（大写）", "小写"], "rule": "大小写都有时以大写为准"}]}`

#### `fields_submit`
- 描述：`提交某份单据的字段值，可一次提交多个。每个字段必须给出引用原文行 refs，工具会校验原文能否推出该值，推不出会拒收并说明原因。原文确实没有该字段时，提交 value=null 并写 note 说明“原文未载明”。`
- 参数：
```json
{"case_id": "C20261120-01", "doc": "D03", "actor": "doc_clerk",
 "fields": [
   {"key": "amount", "value": "5000000.00", "refs": ["D03:L2.2"]},
   {"key": "rate", "value": "3.45", "refs": ["D03:L2.6"]},
   {"key": "drawdown_period_end", "value": null, "refs": [], "note": "原文未载明提款期"},
   {"key": "items", "value": [{"name": "热轧卷板", "amount_with_tax": "1130000.00", "refs": ["D08:L1.12"]}], "refs": ["D08:L1.12"]}]}
```
- 返回 data：
```json
{"accepted": ["amount", "rate", "drawdown_period_end"],
 "rejected": [{"key": "signed_date", "code": "E_UNGROUNDED", "reason": "引用行 D03:L6.2 中没有日期", "hint": "签订日期通常在最后一页签署栏附近"}],
 "required_missing": ["purpose"]}
```
- 实现：`fields/grounding.py::check(spec, value, cited_lines) -> GroundingResult`（第 6.4 节）；通过后写 `field_value`（每个 doc+key 一行，保留最新）与 `field_submission`（全部历史）。
- 护栏：仅 `doc_clerk`；单据必须已分类；key 必须在该类型字段规格中；单次 ≤ 30 个字段。

#### `fields_get`
- 描述：`查看已录入的字段值及其引用原文。可按单据或按字段键名查询，用于核对或调查。`
- 参数：`case_id`、`doc: str | None`、`keys: list[str] | None`
- 返回 data：`{"fields": [{"doc": "D03", "key": "amount", "value": "5000000.00", "refs": ["D03:L2.2"], "text": "人民币（大写）：伍佰万元整 | （小写）：¥5,000,000.00"}]}`

#### `conditions_candidates`
- 描述：`列出授信批复中可能是“放款条件/前提条件/用款要求”的段落，每段带引用编号。用于拆解批复条件。`
- 参数：`case_id`
- 实现：在 credit_approval 单据中，找含“放款前/前提条件/须/应当/提款前/用款条件/其他要求”的行及其后续编号条目（`（一）`、`1.`、`①`）合成段落。
- 返回 data：`{"paragraphs": [{"refs": ["D01:L2.5", "D01:L2.6"], "text": "放款前须提供借款人股东会同意借款的决议，并追加张某某提供连带责任保证。"}]}`

#### `conditions_submit`
- 描述：`保存拆解后的批复条件清单（覆盖之前的提交）。每条写明类别、要求的单据类型、可对应的检查项，并引用批复原文。`
- 参数：`case_id`、`actor`、`conditions: list[ConditionIn]`，`ConditionIn = {text, category, required_doc_types, bound_check_id | null, refs, confidence}`
- 护栏：仅 `condition_analyst`；≤ 30 条；refs 必须在 credit_approval 单据中；`bound_check_id` 必须是已注册检查项。
- 返回 data：`{"saved": 4, "cond_ids": ["K1", "K2", "K3", "K4"]}`

### 3.3 检查与结论

#### `checks_list`
- 描述：`列出检查项：编号、名称、负责角色、所需字段。传 owner 只看自己负责的。`
- 参数：`owner: str | None`
- 返回 data：`{"checks": [{"id": "C-USE-004", "name": "收款人与交易对手一致", "kind": "deterministic", "severity": "blocker", "owner": "payment_reviewer", "needs": ["entrusted_payment.payee_name", "trade_contract.seller_name", "invoice.seller_name"]}]}`

#### `checks_run`
- 描述：`运行你负责的确定性检查项，返回结论。所需字段缺失时返回缺失清单（E_DEPENDENCY），请联系单据录入员补录后重试。同一检查重复运行不会产生重复结论。`
- 参数：`case_id`、`check_ids: list[str]`、`actor`
- 返回 data（紧凑行，节省 token）：
```json
{"results": [
  "F7a2 C-USE-004 fail blocker 收款人与发票销售方不一致 | 证据 D07:L1.9, D08:L1.4",
  "F7a3 C-USE-003 pass major 支付金额被交易合同与发票覆盖"]}
```
- 实现：`review/engine.py::run_checks(case_id, check_ids) -> list[Finding]`：`assemble.build_facts(case_id)` → 规则函数 → 口径叠加 → 幂等写入（键：case_id + check_id + facts_hash + policy_version）。`finding_id` 对外显示前 4 位短号（F7a2），内部全长。
- 护栏：每个 check_id 的 owner 必须等于 actor（主审除外不允许运行）；只接受 deterministic；案件状态须为 reviewing 及之后。

#### `semantic_judge`
- 描述：`运行你负责的语义检查项（如发票品名与用途是否匹配）。判定由固定的判定器完成，置信度不足会自动标为待人工。你可以在结果基础上调查并补充说明，但不能改变结论。`
- 参数：`case_id`、`check_id`、`actor`
- 返回：同 `checks_run`，每行附 `置信度 0.78`。
- 实现：`judge/judge.py::judge(check_id, facts) -> list[Finding]`（第 6.6 节）。

#### `findings_list`
- 描述：`列出当前结论（已被改判的旧结论不显示）。open_only=true 只看不符、提示和待人工项。`
- 参数：`case_id`、`open_only: bool = false`、`group: str | None`（G1…G5）、`owner: str | None`
- 返回 data：`{"items": ["F7a2 C-USE-004 fail blocker 收款人与发票销售方不一致 | owner payment_reviewer | 说明 1 条"], "next": null}`

#### `finding_detail`
- 描述：`查看一条结论的完整信息：期望值、实际值、每条证据的原文及上下各 2 行、成员说明、引用的口径、裁决记录。`
- 参数：`case_id`、`finding_id`（短号或全长）

#### `finding_annotate`
- 描述：`为一条结论补充调查说明（为什么不符、影响、需要补什么）。不改变结论。怀疑是录入错误时设 suspect_extraction=true 并说明你看到的原文。`
- 参数：`case_id`、`finding_id`、`note: str`（≤ 600 字）、`suspect_extraction: bool = false`、`actor`
- 护栏：actor 必须是该检查项 owner 或 chief_reviewer；`suspect_extraction=true` 时自动给 doc_clerk 生成一条复核待办（`case_overview.todos`）。

#### `finding_escalate`
- 描述：`把一条结论交给放款审核员裁决，并写清楚需要人判断的问题。用于证据不足、语义拿不准、条款差异是否实质等情况。`
- 参数：`case_id`、`finding_id`、`question: str`（≤ 200 字，写成审核员能直接回答的问题）、`actor`
- 行为：新建一条 `needs_human` 结论 supersede 原结论；**例外**：原结论为 blocker 且由规则判 fail 时不改状态，只加入人工队列（防止借升级规避不符）。

### 3.4 人工裁决与口径

#### `decision_record`（运行时权限：ask）
- 描述：`记录放款审核员对一条结论的裁决。只能在审核员明确给出裁决后调用，comment 照录审核员的原话。调用时会弹出确认，由审核员批准。`
- 参数：`case_id`、`finding_id`、`action: Literal["CONFIRM","OVERRIDE_PASS","OVERRIDE_FAIL","REQUEST_DOCS"]`、`comment: str`、`promote_to_policy: bool = false`、`actor`
- 护栏：仅 `chief_reviewer`；目标结论必须处于人工队列；生成 `HumanDecision` 与新 Finding（producer=human）。

#### `policy_search`
- 描述：`查看某检查项已生效的审核口径。`
- 参数：`check_id`

#### `policy_propose`
- 描述：`根据一条“沉淀为口径”的裁决起草口径草案，返回草案的自然语言描述、条件和在历史案件上的影响预览。草案不会生效。`
- 参数：`decision_id`、`actor`
- 实现：`policy/proposer.py`（见 20-context-memory）。

#### `policy_activate`（运行时权限：ask）
- 描述：`使一条口径草案生效。调用时会弹出确认，由审核员批准。`
- 参数：`policy_id`、`actor`
- 护栏：目标检查项 `policy_eligible` 校验；冲突检测。

### 3.5 意见书

#### `report_draft`
- 描述：`写入意见书摘要并生成意见书草稿。结论由系统按固定规则推导并返回，你只能照抄，不能修改。存在待人工项时结论必为“提交人工”。`
- 参数：`case_id`、`summary: str`（3–5 句，只陈述事实）、`actor`
- 返回 data：`{"verdict": "approve_after_docs", "verdict_text": "补件后放款", "counts": {...}, "missing_docs": [{"doc_type": "board_resolution", "reason": "批复要求提供股东会决议（K2）"}]}`
- 护栏：仅 `chief_reviewer`。

#### `report_render`
- 描述：`把意见书渲染为 Markdown 和 HTML 文件，返回文件路径。`
- 参数：`case_id`、`actor`
- 返回 data：`{"markdown": "/.../report.md", "html": "/.../report.html"}`

#### `report_finalize`（运行时权限：ask）
- 描述：`审核员确认定稿。定稿后案件关闭，本案发票登记进发票登记簿。调用时会弹出确认。`
- 参数：`case_id`、`actor`
- 护栏：不得存在待人工项。

## 4. 权限矩阵（`guards.py` 中的常量）

| 工具 | chief | clerk | condition | completeness | contract | payment |
|---|---|---|---|---|---|---|
| case_open / report_* / decision_record / policy_propose / policy_activate | ✓ | | | | | |
| doc_classify / fields_submit | | ✓ | | | | |
| seal_inspect | | ✓ | | | ✓ | |
| conditions_submit | | | ✓ | | | |
| checks_run / semantic_judge | | | 自己的检查项 | 自己的 | 自己的 | 自己的 |
| finding_annotate / finding_escalate | ✓ | | 自己的 | 自己的 | 自己的 | 自己的 |
| 只读工具 | 全部角色 |

可见性与权限是两回事：本矩阵是服务端**允许**什么；角色端点**展示**什么以角色卡 `tools` 为准，通常更窄（例如 doc_clerk 看不到 `findings_list`）。`tests/unit/test_role_tools.py` 断言：角色卡 `tools` ⊆ 本矩阵允许的工具，且 3 个 ask 工具只出现在 chief_reviewer 的 `tools` 中。

## 5. 存储表（`store/models.py`）

| 表 | 主键 | 列 |
|---|---|---|
| case | case_id | path, review_date, status, opened_at, decided_at |
| document | (case_id, doc) | file, sha256, pages, text_layer_pages, doc_type, version, classified_by, evidence_refs |
| field_value | (case_id, doc, key) | value_json, refs_json, note, accepted_at |
| field_submission | id | case_id, doc, key, value_json, refs_json, result, code, reason, actor, at |
| condition | (case_id, cond_id) | text, category, required_doc_types, bound_check_id, refs, confidence |
| finding | finding_id | case_id, check_id, version, status, severity, title, message, expected, actual, evidence_json, confidence, producer_json, policy_refs, supersedes, facts_hash, created_at |
| finding_note | id | finding_id, actor, note, suspect_extraction, at |
| human_queue | finding_id | case_id, question, asked_by, at, resolved_by_decision |
| human_decision | decision_id | case_id, finding_id, action, comment, promote_to_policy, at |
| policy / policy_hit | 见 20-context-memory | |
| invoice_registry | invoice_no | case_id, amount_with_tax, at |
| report | case_id | verdict, summary, markdown_path, html_path, finalized |
| tool_call | id | case_id, tool, actor, args_sha, ok, code, ms, at |

## 6. 能力模块

### 6.1 `docs/ingest.py`
```python
def open_case(path: Path, review_date: date | None, actor: str) -> CaseOpenResult:
    """复制文件到 LR_HOME/cases/<case_id>/docs/；sha256；pdfplumber 取页数；
    每页文本层字符数 < 20 视为扫描页；按文件名排序分配 D01..；第 1 页取标题行。"""
```

### 6.2 `docs/ocr.py`
```python
async def ocr_page(png: Path) -> list[OcrLine]:
    """视觉模型转写：提示词要求“按阅读顺序逐行输出，表格行用 | 分隔列，不要补全或改写”；
    返回 [{text}]（不要求坐标）；按图片 sha256 缓存。OcrLine 行号与文本层规则相同。"""
```

### 6.3 `docs/seals.py`
```python
def inspect(case_id: str, doc: str) -> SealReport:
    """1. 选页：含“盖章|签字|签章|（公章）”标签行的页，默认最后一页
    2. 标签定位：在行中找 借款人/贷款人/保证人/抵押人/出卖人/买受人/法定代表人 + （盖章|签字）
    3. 渲染 150dpi；红色掩码 HSV(H<10 或 >170, S>80, V>60)；连通域面积 > 1500px 且宽高比 0.75–1.33 视为印章
    4. 印章中心距标签 bbox ≤ 200pt 归属该标签；签字区：标签右侧 200×60pt 内非文本层深色像素占比 > 2% 视为有签字
    5. 置信度 = 依据面积、圆度、距离的线性组合（系数见代码常量）；0.4–0.8 之间且配置了 VLM 时用视觉模型复核"""
```

### 6.4 `fields/grounding.py`（原文佐证校验）
```python
def check(spec: FieldSpec, value: Any, cited: list[Line]) -> GroundingResult:
    """返回 accepted | rejected(code, reason, hint)，以及归一化后的值。"""
```
| 字段类型 | 归一化 | 佐证规则 |
|---|---|---|
| `text` | NFKC、去空白 | 归一化值是引用文本的子串 |
| `org` | `normalize_org_name` | 同上（两边都归一化） |
| `amount` | Decimal 两位 | 从引用文本中抽出所有金额（阿拉伯数字含千分位/¥/元/万元；中文大写）任一相等 |
| `rate` | Decimal（百分数） | 引用文本中的百分数任一相等 |
| `date` | ISO | 引用文本中的日期（YYYY年M月D日 / YYYY-MM-DD / YYYY.M.D / YYYY/M/D）任一相等 |
| `months` | int | “N个月 / N年 / 中文数字”换算后相等，或引用文本含起止日期且月差相等 |
| `bool` | true/false | 引用非空即可；记 `grounding="weak"` |
| `list` | 逐行 | 每行的 name 子串 + amount 金额规则 |
| `null` | — | 必须带 note；必填字段为 null 计入 `required_missing` 但不阻断 |

冲突：同一 doc+key 已有不同的已接受值时返回 E_CONFLICT，提示“如原文自身矛盾（如大小写金额不一致），按字段规格的 rule 选值并在 note 写明”。带 note 重新提交即覆盖，历史保留。

### 6.5 `fields/assemble.py`
```python
def build_facts(case_id: str) -> tuple[CaseFacts, str]:
    """按 doc_type 把 field_value 装配为 CaseFacts（schemas/facts.py），每个 Fact 的 evidence
    取第一个 ref 对应行（doc、页、bbox、原文）。返回 (facts, facts_hash)；facts_hash 为规范化 JSON 的 sha256。"""
```

### 6.6 `judge/judge.py`
```python
async def judge(check_id: str, facts: CaseFacts) -> list[Finding]:
    """1. 确定性预判：两侧文本归一化后相等 → pass(confidence=1.0)，不调模型
    2. 组装最小输入（只给该检查需要的字段原文），渲染 prompts/<check_id>.md
    3. 调 LLM（temperature=0，JSON 输出 JudgeOut）；按 (check_id, 输入 sha256, 模型名, 提示词 sha256) 缓存
    4. 映射：consistent 且 conf ≥ T → pass；inconsistent 且 conf ≥ T → fail；其余 → needs_human
       T = settings.semantic_threshold（默认 0.85）"""

class JudgeOut(BaseModel):
    verdict: Literal["consistent", "inconsistent", "uncertain"]
    confidence: float
    rationale: str = Field(max_length=300)
    key_terms: list[str]
```

### 6.7 `report/`
```python
def draft(case_id: str, summary: str) -> DraftResult:      # 调 derive_verdict；汇总 G2 缺件为 missing_docs
def render(case_id: str) -> RenderResult:                  # Jinja2 → report.md；markdown-it → report.html
def finalize(case_id: str) -> None:                        # 校验无待人工；发票入登记簿；状态 decided
```
意见书模板章节：基本信息 → 审核结论 → 摘要 → 问题清单（按严重级别，含证据原文与成员说明）→ 待补材料 → 人工裁决记录 → 适用口径 → 检查项全表。
