# 03 审核检查项目录

20 个检查项，分 5 组（G1 批复 3、G2 材料 3、G3 合同 5、G4 支付 7、G5 日期 2）。每项的元数据以 `CheckSpec` 写在代码里（`rules/*.py` 或 `semantic/*.py`），本表与代码必须一致：
`tests/unit/test_catalog_sync.py` 解析本文件表格与 `registry.all_specs()` 比对。

依据一栏：公开法规只写名称，**条款号未经人工核对前一律写“条款号待核对”**，禁止编造条款号。

## 3.1 总表

| check_id | 名称 | 组 | 严重级别 | 类型 | 可被口径放宽 | 可补件 | 负责成员 | 覆盖的合成缺陷 |
|---|---|---|---|---|---|---|---|---|
| C-APR-001 | 授信批复在有效期内 | G1 | blocker | deterministic | 否 | 否 | condition_analyst | 批复过期 |
| C-APR-002 | 批复放款前提条件逐条落实 | G1 | major | semantic | 是 | 是 | condition_analyst | 前提条件未落实 |
| C-APR-003 | 提款金额不超过可用额度 | G1 | blocker | deterministic | 否 | 否 | condition_analyst | 超额度 |
| C-DOC-001 | 必备材料齐全 | G2 | major | deterministic | 是 | 是 | completeness_reviewer | 材料缺失 |
| C-DOC-002 | 批复要求的附加材料已提供 | G2 | major | deterministic | 是 | 是 | completeness_reviewer | 附加材料缺失 |
| C-DOC-003 | 材料有效（执照、决议） | G2 | major | deterministic | 否 | 是 | completeness_reviewer | 执照过期、决议事项不符 |
| C-CON-001 | 借款合同要素与批复一致 | G3 | blocker | deterministic | 否 | 否 | contract_reviewer | 金额/期限/利率/用途/借款人与批复不符 |
| C-CON-002 | 担保合同与批复、主合同一致 | G3 | major | deterministic | 否 | 是 | contract_reviewer | 担保人/方式/主债权与主合同不一致 |
| C-CON-003 | 主体名称与证件号跨单据一致 | G3 | major | deterministic | 否 | 是 | contract_reviewer | 借款人名称或代码不一致 |
| C-CON-004 | 签署版与审批版关键条款一致 | G3 | blocker | deterministic | 否 | 否 | contract_reviewer | 合同版本被改动 |
| C-CON-005 | 签章完整 | G3 | major | visual | 否 | 是 | contract_reviewer | 缺签字或缺章 |
| C-USE-001 | 贷款用途前后一致 | G4 | major | semantic | 是 | 否 | payment_reviewer | 提款用途与批复用途不符 |
| C-USE-002 | 发票品名与交易标的、贷款用途匹配 | G4 | major | semantic | 是 | 是 | payment_reviewer | 发票用途不符 |
| C-USE-003 | 支付金额被交易合同与发票覆盖 | G4 | major | deterministic | 否 | 是 | payment_reviewer | 发票金额不足 |
| C-USE-004 | 收款人与交易对手一致 | G4 | blocker | deterministic | 否 | 否 | payment_reviewer | 收款人与卖方不一致 |
| C-USE-005 | 收款方主营业务与采购内容匹配 | G4 | major | semantic | 是 | 否 | payment_reviewer | 主营业务不匹配 |
| C-USE-006 | 发票未在其他放款中使用 | G4 | blocker | deterministic | 否 | 否 | payment_reviewer | 发票重复使用 |
| C-USE-007 | 达到门槛的提款采用受托支付 | G4 | major | deterministic | 否 | 是 | payment_reviewer | 应受托未受托 |
| C-DATE-001 | 交易合同与发票日期逻辑 | G5 | major | deterministic | 是 | 是 | payment_reviewer | 发票早于合同 |
| C-DATE-002 | 合同签署与提款日期逻辑 | G5 | major | deterministic | 否 | 否 | contract_reviewer | 日期矛盾 |
## 3.2 逐项规格

格式：**输入**（读哪些事实）→ **判定**（伪代码）→ **证据**（FAIL 时引用哪些 Fact.evidence）→ **边界**（缺字段、不适用）。

### G1 批复条件

**C-APR-001 授信批复在有效期内**
- 输入：`approval.valid_from`、`approval.valid_to`、`drawdown.planned_date`（缺则用 `review_date`）
- 判定：`valid_from <= d <= valid_to` → PASS；否则 FAIL
- 证据：`approval.valid_to.evidence`、`drawdown.planned_date.evidence`
- 边界：无批复 → 交给 C-DOC-001 报缺件，本项 NOT_APPLICABLE；有效期字段缺 → NEEDS_HUMAN

**C-APR-002 批复放款前提条件逐条落实**（semantic）
- 输入：`approval_conditions`（批复条件解析员写入）、全部事实
- 判定：对每条 `category in {pre_disbursement, documents, guarantee}` 的条件：
  - 有 `bound_check_id` → 结论跟随该检查项（该项 PASS 则本条件 PASS）
  - 否则调 `semantic.condition_satisfied(cond, facts)` → 返回 `{satisfied, confidence, evidence}`；`confidence < SEMANTIC_PASS_THRESHOLD` → NEEDS_HUMAN
- 输出：每条条件一条 Finding（`title` 写条件原文前 30 字）
- 边界：`approval_conditions` 为空且批复中能识别到“前提条件/放款条件”字样 → NEEDS_HUMAN（解析失败）

**C-APR-003 提款金额不超过可用额度**
- 判定：`drawdown.amount <= approval.credit_limit - approval.used_amount`，且 `<= loan_contract.amount`
- 证据：三处金额的 evidence

### G2 材料齐全与有效

**C-DOC-001 必备材料齐全**
- 输入：`documents`、`approval.product`、`drawdown.payment_method`、`approval.guarantee_types`
- 判定：必备清单 = `requirements.yaml` 按（品种 × 支付方式 × 担保方式）查表；逐类缺失各出一条 FAIL（`missing_doc`）
- 清单文件：`src/loanreview/rules/requirements.yaml`，示例：

```yaml
- when: {product: 流动资金贷款, payment_method: 受托支付}
  require: [credit_approval, loan_contract, drawdown_application, entrusted_payment_application, trade_contract, invoice, payee_license]
- when: {guarantee_type: 保证}
  require: [guarantee_contract]
- when: {guarantee_type: 抵押}
  require: [mortgage_contract]
```

**C-DOC-002 批复要求的附加材料已提供**
- 输入：`approval_conditions[category=documents].required_doc_types`
- 判定：每个要求的类型在 `documents` 中存在

**C-DOC-003 材料有效**
- 判定：`payee_license.valid_to is None or >= review_date`；股东会决议日期 ≤ 借款合同签署日，且 `approves_borrowing=True`（批复要求决议时）

### G3 合同一致性与签章

**C-CON-001 借款合同要素与批复一致**（取 `signed_loan_contract()`）
| 要素 | 规则 |
|---|---|
| 借款人 | `normalize_org_name` 后相等；统一社会信用代码相等 |
| 金额 | `contract.amount <= approval.credit_limit` |
| 利率 | `rate_min <= contract.rate <= rate_max` |
| 期限 | `contract.term_months <= approval.term_months_max` |
| 品种 | 字符串归一化后相等 |
| 用途 | 交给 C-USE-001，本项不判 |
每个不一致单独一条 FAIL。

**C-CON-002 担保合同与批复、主合同一致**
- 每份担保合同：`principal_contract_no == loan_contract.contract_no`；`principal_amount >= loan_contract.amount`；`guarantor_name ∈ approval.guarantor_names`；担保方式与批复一致
- 批复列出的担保人，每人都要有对应担保合同（否则 FAIL，`expected` 写担保人名）

**C-CON-003 主体名称与证件号跨单据一致**
- 借款人：批复、借款合同、提款申请、担保合同中的借款人名称与代码两两一致

**C-CON-004 签署版与审批版关键条款一致**
- 仅当同时存在 `version_label=approved` 与 `signed` 的借款合同
- 对 `key_clauses` 逐条比对（文本归一化：去空白、统一标点）；差异条款各出一条 FAIL，`expected`=审批版原文，`actual`=签署版原文，证据指向两个版本的条款位置
- 金额、利率、期限三个字段也单独比对

**C-CON-005 签章完整**（visual）
- 输入：各合同 `seals.*`（由 extraction 用版式规则 + 视觉模型判断签章区是否有印章/签字图像）
- 判定：任一必需签章 `value is False` → FAIL；`value is None` 或置信度 < 0.8 → NEEDS_HUMAN

### G4 用途与受托支付

**C-USE-001 贷款用途前后一致**（semantic）
- 先做确定性比对：三处用途归一化后相等 → PASS
- 否则调 `semantic.purpose_consistent(a, b, c)` → 置信度不足 NEEDS_HUMAN；判不一致 FAIL

**C-USE-002 发票品名与交易标的、贷款用途匹配**（semantic，口径演进的主演示项）
- 先查生效口径（policy overlay 在引擎外层统一做）
- 每张发票每个品名：`semantic.item_matches(item_name, trade_contract.subject, loan.purpose)`

**C-USE-003 支付金额被交易合同与发票覆盖**
- `entrusted_payment.amount <= trade_contract.amount - trade_contract.paid_amount`
- `entrusted_payment.amount <= sum(invoice.total_with_tax)`（同一交易合同项下）
- 发票全部缺失时：按 `requirements.yaml` 是否允许“发票后补”决定 FAIL 或 WARN

**C-USE-004 收款人与交易对手一致**（**参考实现**，见 `rules/payment.py`）

**C-USE-005 收款方主营业务与采购内容匹配**（semantic）
- `semantic.scope_covers(payee_license.business_scope, trade_contract.subject)`

**C-USE-006 发票未在其他放款中使用**
- `invoice.invoice_no` 不在 `invoice_registry` 中（排除本案件）；命中 → FAIL，`actual` 写已使用的案件号

**C-USE-007 达到门槛的提款采用受托支付**
- `drawdown.amount >= settings.ENTRUSTED_PAYMENT_THRESHOLD` 且 `payment_method != 受托支付` → FAIL
- 门槛是示例银行配置项，不在代码里写死数字

### G5 日期逻辑

**C-DATE-001 交易合同与发票日期逻辑**：`invoice.invoice_date >= trade_contract.signed_date`
**C-DATE-002 合同签署与提款日期逻辑**：`approval.approved_date <= loan_contract.signed_date <= drawdown.application_date <= drawdown.planned_date <= loan_contract.drawdown_period_end`，逐对比较，违反哪一对报哪一对

## 3.3 引擎调用顺序

`review/engine.py::review(ctx, mode)`：

1. `rules` 全部确定性检查（同步、毫秒级）
2. `semantic` 检查（并发调用 LLM，单项超时 30s，超时 → NEEDS_HUMAN）
3. `policy.apply(findings, ctx)`：对 `policy_eligible` 的检查项，若生效口径的 `when` 成立，则新建 Finding（`producer.kind="policy"`、`supersedes` 原 Finding、`policy_refs=[policy_id]`）
4. 写库，返回“当前结论”视图

蜂群模式下，第 1–3 步由各成员经 MCP 工具 `rules.run(check_ids=...)` 分组触发，引擎逻辑不变。

## 3.4 写新规则的步骤（给 AI 编码代理）

1. 在本文件 3.1 表格和 3.2 规格里确认该项定义；不清楚就停下来标注“待确认”。
2. 在 `rules/<group>.py` 写 `CheckSpec` + 函数，结构照抄 `rules/payment.py::check_payee_matches_counterparty`。
3. 在 `tests/unit/test_rule_<check_id>.py` 写至少四类用例：不适用、缺字段、通过、每种不一致各一条。
4. `make test`，再 `make eval SPLIT=dev MODE=pipeline`，确认该项在 dev 集上的召回率 ≥ 0.95、误报率 ≤ 0.05。

## 3.5 本地首版执行边界（2026-10-22）

目前已注册 20 项检查：15 项确定性函数，4 项语义检查与 1 项签章检查。未配置模型时，
语义层只对带证据且置信度足够的原文精确一致、已核验规则绑定给出 PASS；表述不同、材料不足、
未识别的签章一律 NEEDS_HUMAN，不将相似词或合成答案当作判断结果。

- `semantic.run_semantic(ctx, check_ids=None, findings=None, threshold=.85)` 是本地入口；模型能力尚未接入。
- 每个字段、单据、发票品名和批复条件都有稳定 `subject_key`，同一检查项下的多条问题必须全部保留。
- 缺关键字段或置信度低于 0.8 转人工。比较通过需可追溯证据；材料存在性检查依据案件单据清单。
- 签署合同不得回退到审批版；版本比对按合同编号唯一关联，条款抽取不完整时转人工核对删改。
- 支付与发票按交易合同编号关联；仅有一份交易合同时可用唯一关联，多个候选且关联缺失时转人工。
  不将其他交易发票汇总用于覆盖本笔付款，不重复累计同号发票。
- 收款对手缺失时不得 PASS。收款账号在任一侧提供时要求另一侧可核验；双方均未抽到账号时，
  本地名称一致性结论仅涵盖已提供字段，账号完整性仍应由完整字段规格/人工复核补齐。
- 门槛读取案件配置快照 `entrusted_payment_threshold`；缺配置时转人工，不使用默认银行门槛。
- 执照缺失有效期不等于长期；只有明确且带证据的 `valid_indefinitely=True` 可认定长期。
- 本地材料清单只支持示例流动资金贷款，其他品种转人工配置。`requirements.yaml` 是清单说明，
  运行时常量由目录同步测试核对；规则函数不读取文件。发票后补须在案件快照中显式允许。
- 当前未接入 OCR/视觉判断；正常演示案件仍可能有逐合同、逐签章待人工项。该行为会降低自动结论准确率，
  评测应如实呈现，并分别报告确定性缺陷检出与自动核验覆盖，不能把待人工改写为通过以提升指标。
