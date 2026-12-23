# 检查项目录（工具 `checks_run` / `semantic_judge` 的业务规则）

20 个检查项，分 5 组（G1 批复 3、G2 材料 3、G3 合同 5、G4 支付 7、G5 日期 2）。
输入一律来自 `fields/assemble.py::build_facts()` 装配的 `CaseFacts`，即单据录入员提交并通过原文佐证的字段；
C-CON-004 额外读取两个版本合同的原文行，C-CON-005 读取 `seal_inspect` 的结果，C-APR-002 读取 `conditions_submit` 的条件。
每项元数据以 `CheckSpec` 写在 `rules/*.py`（确定性）或 `judge/specs.py`（语义/视觉）中，本表与代码必须一致：
`tests/unit/test_catalog_sync.py` 解析本文件表格与 `registry.all_specs()` 比对。

所需字段缺失时，`checks_run` 返回 `E_DEPENDENCY` 和缺失清单（例如 `["entrusted_payment_application.payee_name"]`），不产生结论；
审查员据此联系单据录入员补录。字段已录为 null（原文未载明）时，规则产生 `needs_human`（缺字段）结论。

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
  - 有 `bound_check_id` → 结论跟随该检查项的当前结论（该项尚未运行时为 NEEDS_HUMAN，说明“依赖 <check_id> 未运行”）
  - 否则调判定器 `judge/prompts/C-APR-002.md`，输入 = 条件原文 + 该条件 `required_doc_types` 对应单据的已录入字段；置信度 < 阈值 → NEEDS_HUMAN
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
- 仅当同时存在 `version=approved` 与 `signed` 的借款合同
- 工具内比对，不依赖录入：`rules/clauses.py::split_clauses(lines)` 按行首“第X条”切分两个版本的原文；
  逐条归一化（NFKC、去空白、统一中英文标点）后比对；差异条款各出一条 FAIL，`expected`=审批版原文，`actual`=签署版原文，证据为两个版本的条款首行
- 金额、利率、期限三个已录入字段也单独比对
- 仅标点/空白差异不报

**C-CON-005 签章完整**（visual）
- 输入：各合同的 `seals.*`（`seal_inspect` 写入，带置信度）
- 判定：任一必需签章 `present=false` 且置信度 ≥ 0.8 → FAIL；未检测或置信度 < 0.8 → NEEDS_HUMAN

### G4 用途与受托支付

**C-USE-001 贷款用途前后一致**（semantic）
- 先做确定性比对：批复、借款合同、提款申请三处用途归一化后相等 → PASS
- 否则调判定器 `judge/prompts/C-USE-001.md`，输入三处用途原文 → 置信度不足 NEEDS_HUMAN；判不一致 FAIL

**C-USE-002 发票品名与交易标的、贷款用途匹配**（semantic，口径演进的主演示项）
- 口径叠加在判定之后统一进行
- 每张发票每个品名一条结论：判定器输入 = 品名、交易合同标的、贷款用途

**C-USE-003 支付金额被交易合同与发票覆盖**
- `entrusted_payment.amount <= trade_contract.amount - trade_contract.paid_amount`
- `entrusted_payment.amount <= sum(invoice.total_with_tax)`（同一交易合同项下）
- 发票全部缺失时：按 `requirements.yaml` 是否允许“发票后补”决定 FAIL 或 WARN

**C-USE-004 收款人与交易对手一致**（**参考实现**，见 `rules/payment.py`）

**C-USE-005 收款方主营业务与采购内容匹配**（semantic）
- 判定器输入 = 收款方经营范围原文、交易合同标的

**C-USE-006 发票未在其他放款中使用**
- `invoice.invoice_no` 不在 `invoice_registry` 中（排除本案件）；命中 → FAIL，`actual` 写已使用的案件号

**C-USE-007 达到门槛的提款采用受托支付**
- `drawdown.amount >= settings.ENTRUSTED_PAYMENT_THRESHOLD` 且 `payment_method != 受托支付` → FAIL
- 门槛是示例银行配置项，不在代码里写死数字

### G5 日期逻辑

**C-DATE-001 交易合同与发票日期逻辑**：`invoice.invoice_date >= trade_contract.signed_date`
**C-DATE-002 合同签署与提款日期逻辑**：`approval.approved_date <= loan_contract.signed_date <= drawdown.application_date <= drawdown.planned_date <= loan_contract.drawdown_period_end`，逐对比较，违反哪一对报哪一对

## 3.3 工具内的执行顺序

`review/engine.py`：

```python
def run_checks(case_id: str, check_ids: list[str]) -> list[Finding]:
    facts, facts_hash = build_facts(case_id)
    missing = dependency_gaps(check_ids, facts)          # 依据 CheckSpec.needs
    if missing: raise DependencyMissing(missing)         # 工具层转成 E_DEPENDENCY
    raw = [f for cid in check_ids for f in registry.get(cid).fn(facts)]
    final = policy.apply(raw, facts, policy_repo.active(), registry.all_specs())
    return finding_repo.append_idempotent(final, facts_hash, policy_repo.version())

async def run_semantic(case_id: str, check_id: str) -> list[Finding]:
    facts, facts_hash = build_facts(case_id)
    raw = await judge.judge(check_id, facts)             # 单次 30s 超时 → needs_human
    final = policy.apply(raw, facts, ...)
    return finding_repo.append_idempotent(final, facts_hash, policy_repo.version())
```

`CheckSpec` 增加字段 `needs: tuple[str, ...]`（如 `"entrusted_payment_application.payee_name"`），供依赖检查与 `checks_list` 展示。

## 3.4 写新规则的步骤（给 AI 编码代理）

1. 在本文件 3.1 表格和 3.2 规格里确认该项定义；不清楚就停下来标注“待确认”。
2. 在 `rules/<group>.py` 写 `CheckSpec` + 函数，结构照抄 `rules/payment.py::check_payee_matches_counterparty`。
3. 在 `tests/unit/test_rule_<check_id>.py` 写至少四类用例：不适用、缺字段、通过、每种不一致各一条。
4. `make test`；再用 `evals/run_rules_only.py --split dev`（用标准答案字段直接跑规则，不经智能体）确认该项召回率 ≥ 0.95、误报率 ≤ 0.05。
