# 字段规格（单据录入员的录入清单）

每类单据一个 YAML：`src/loanreview/fields/specs/<doc_type>.yaml`，结构：

```yaml
doc_type: loan_contract
version: 1
fields:
  - key: amount
    label: 借款金额
    type: amount            # text | org | amount | rate | date | months | bool | list
    required: true
    hints: ["借款金额", "人民币（大写）", "小写"]
    rule: "大小写都有时以大写为准；不一致时在 note 写明"
```

收到脱敏表头后：中文表头写进 `label` 与 `hints` 第一位，`key` 不变。`field_spec` 工具原样返回这些信息给智能体。

## 各类单据字段

类型说明：text 文本｜org 机构名｜amount 金额（元）｜rate 年利率百分数｜date 日期｜months 月数｜bool 是否｜list 明细行

### credit_approval 授信批复
| key | label | type | 必填 | hints |
|---|---|---|---|---|
| approval_no | 批复编号 | text | ✓ | 批复编号、文号 |
| borrower_name | 借款人 | org | ✓ | 借款人、授信申请人 |
| borrower_uscc | 借款人统一社会信用代码 | text | ✓ | 统一社会信用代码 |
| product | 授信品种 | text | ✓ | 业务品种、授信品种 |
| credit_limit | 授信额度 | amount | ✓ | 授信金额、额度 |
| used_amount | 已用额度 | amount | | 已用、已提款 |
| purpose | 用途 | text | ✓ | 用途、资金用途 |
| rate_min | 利率下限 | rate | ✓ | 利率、年利率不低于 |
| rate_max | 利率上限 | rate | ✓ | 利率、年利率不高于 |
| term_months_max | 期限上限 | months | ✓ | 期限、不超过 |
| guarantee_types | 担保方式 | text | ✓ | 担保方式（多种用逗号分隔，如“保证,抵押”） |
| guarantor_names | 保证人/抵押人 | text | | 保证人、抵押人（逗号分隔） |
| valid_from | 批复生效日 | date | ✓ | 有效期自 |
| valid_to | 批复到期日 | date | ✓ | 有效期至 |
| approved_date | 批复日期 | date | ✓ | 批复日期、落款日期 |

批复中的放款条件不在这里录入，由批复条件解析员用 `conditions_submit` 提交。

### loan_contract 借款合同（审批版与签署版各录一次）
| key | label | type | 必填 |
|---|---|---|---|
| contract_no | 合同编号 | text | ✓ |
| borrower_name | 借款人 | org | ✓ |
| borrower_uscc | 借款人统一社会信用代码 | text | ✓ |
| lender_name | 贷款人 | org | ✓ |
| amount | 借款金额 | amount | ✓ |
| currency | 币种 | text | ✓ |
| rate | 执行年利率 | rate | ✓ |
| term_months | 借款期限 | months | ✓ |
| purpose | 借款用途 | text | ✓ |
| repayment_method | 还款方式 | text | |
| drawdown_period_end | 提款期截止日 | date | |
| signed_date | 签订日期 | date | ✓ |

签章字段 `seals.borrower_seal / legal_rep_signature / counterparty_seal` 由 `seal_inspect` 写入，不手工录入。
关键条款比对（C-CON-004）由工具直接比对两个版本的原文，不需要录入。

### guarantee_contract 保证合同 / mortgage_contract 抵押合同
| key | label | type | 必填 |
|---|---|---|---|
| contract_no | 合同编号 | text | ✓ |
| guarantor_name | 保证人/抵押人 | org | ✓ |
| guarantee_type | 担保方式 | text | ✓ |
| principal_contract_no | 主合同编号 | text | ✓ |
| principal_amount | 被担保主债权金额 | amount | ✓ |
| signed_date | 签订日期 | date | ✓ |

### drawdown_application 提款申请书
| key | label | type | 必填 |
|---|---|---|---|
| application_date | 申请日期 | date | ✓ |
| amount | 提款金额 | amount | ✓ |
| purpose | 用途 | text | ✓ |
| planned_date | 计划提款日 | date | ✓ |
| loan_contract_no | 借款合同编号 | text | ✓ |
| payment_method | 支付方式 | text | ✓ |

### entrusted_payment_application 受托支付申请书
| key | label | type | 必填 |
|---|---|---|---|
| payee_name | 收款人名称 | org | ✓ |
| payee_account | 收款账号 | text | ✓ |
| payee_bank | 开户行 | text | ✓ |
| amount | 支付金额 | amount | ✓ |
| trade_contract_no | 交易合同编号 | text | ✓ |

### trade_contract 交易（购销）合同
| key | label | type | 必填 |
|---|---|---|---|
| contract_no | 合同编号 | text | ✓ |
| buyer_name | 买方 | org | ✓ |
| seller_name | 卖方 | org | ✓ |
| subject | 标的物 | text | ✓ |
| amount | 合同总金额 | amount | ✓ |
| paid_amount | 已付款 | amount | |
| signed_date | 签订日期 | date | ✓ |
| seller_account | 卖方收款账号 | text | |
| seller_bank | 卖方开户行 | text | |

### invoice 发票（每张一份单据）
| key | label | type | 必填 |
|---|---|---|---|
| invoice_no | 发票号码 | text | ✓ |
| invoice_date | 开票日期 | date | ✓ |
| seller_name | 销售方名称 | org | ✓ |
| seller_uscc | 销售方统一社会信用代码 | text | ✓ |
| buyer_name | 购买方名称 | org | ✓ |
| items | 货物或服务明细 | list（name: text, amount_with_tax: amount） | ✓ |
| total_with_tax | 价税合计 | amount | ✓ |

### payee_license 收款方营业执照
| key | label | type | 必填 |
|---|---|---|---|
| name | 名称 | org | ✓ |
| uscc | 统一社会信用代码 | text | ✓ |
| business_scope | 经营范围 | text | ✓ |
| valid_to | 营业期限至 | date | ✓（“长期”提交 null 并写 note） |

### board_resolution 股东会/董事会决议
| key | label | type | 必填 |
|---|---|---|---|
| resolution_date | 决议日期 | date | ✓ |
| matters | 决议事项 | text | ✓ |
| approves_borrowing | 是否同意借款 | bool | ✓ |
| approves_guarantee | 是否同意担保 | bool | |
