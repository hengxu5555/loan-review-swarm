---
name: lr-condition
description: 授信批复放款条件的拆解与 G1 批复检查细则。把批复中的“放款前须…”“用款要求”拆成结构化条件、判断类别与对应检查项、运行 C-APR-001/002/003 时使用。
version: 0.2.0
tags: [loan-review, approval]
allowed_tools: [case_overview, conditions_candidates, doc_read, doc_search, conditions_submit, checks_list, checks_run, semantic_judge, findings_list, finding_detail, finding_annotate, finding_escalate, policy_search]
---

# 批复条件拆解细则

以下数值、名称、案件号和引用仅为 synthetic 示例，实际操作须替换为本案工具返回。

## 0. 开始与恢复
- 不确定进度时，先 `case_overview` 看条件是否已保存，再 `findings_list(owner="condition_analyst")`；已保存的条件不要重复提交，已有结论且事实未变的检查不要重跑。
- 你的工具列表里这些工具带前缀 `mcp_lr_`（如 `mcp_lr_checks_run`），本 Skill 写的是去掉前缀的名字。

## 1. 拆解规则
- 一条条件 = 一个可以独立核对的要求。“提供 A 并追加 B 担保”是两条。
- 只拆“放款前或用款时必须满足的要求”。授信额度、期限、利率、担保方式这些基本要素已作为字段录入，不再拆为条件。
- 每条都引用批复原文（候选段落给出的 refs）。

## 2. 类别（详见 `references/categories.md`）
| category | 含义 | 例 |
|---|---|---|
| pre_disbursement | 放款前必须完成的事项 | 放款前办妥抵押登记 |
| documents | 必须提供的材料 | 提供股东会同意借款的决议 |
| guarantee | 担保相关要求 | 追加模拟保证人甲提供连带责任保证 |
| purpose | 用途限制 | 贷款仅用于采购原材料，不得用于股权投资 |
| amount | 金额或比例限制 | 单笔提款不超过 300 万元 |
| other | 以上都不是 | 按季报送财务报表 |

## 3. 对应检查项（bound_check_id）

下表为调查线索，具体绑定由服务端校验，不是可任意选择的通过路径。决议是否提供与有效性分别由 C-DOC-002、C-DOC-003 覆盖；追加特定保证人不能仅凭存在保证合同视为落实。已有条件的原文、材料要求、分类、来源和置信度保护仍有效，工具拒收时按错误提示处理。
| 条件内容 | bound_check_id | required_doc_types |
|---|---|---|
| 提供决议 | C-DOC-002（材料是否提供） | [board_resolution] |
| 提供某材料（非决议） | C-DOC-002 | [对应类型] |
| 追加保证人/抵押人 | C-CON-002 | [guarantee_contract] 或 [mortgage_contract] |
| 采用受托支付 | C-USE-007 | [entrusted_payment_application] |
| 用途限制 | C-USE-001 | [] |
| 单笔金额限制 | null（由 C-APR-002 判定器判断） | [drawdown_application] |
| 无法对应 | null | 视内容 |

## 4. 示例
以下为 `conditions_submit` 参数；refs 应来自本案 conditions_candidates，返回 saved/cond_ids 后逐条核对。
候选段落：“三、放款条件：1. 放款前须提供借款人股东会同意本次借款的决议；2. 追加模拟保证人甲提供连带责任保证；3. 贷款资金须采用受托支付方式支付给交易对手。”

```json
{"case_id":"<case_id>","actor":"condition_analyst","conditions": [
  {"text": "放款前须提供借款人股东会同意本次借款的决议", "category": "documents",
   "required_doc_types": ["board_resolution"], "bound_check_id": "C-DOC-002", "refs": ["D01:L2.6"], "confidence": 0.95},
  {"text": "追加模拟保证人甲提供连带责任保证", "category": "guarantee",
   "required_doc_types": ["guarantee_contract"], "bound_check_id": "C-CON-002", "refs": ["D01:L2.7"], "confidence": 0.95},
  {"text": "贷款资金须采用受托支付方式支付给交易对手", "category": "pre_disbursement",
   "required_doc_types": ["entrusted_payment_application"], "bound_check_id": "C-USE-007", "refs": ["D01:L2.8"], "confidence": 0.9}]}
```

## 5. G1 检查的调查要点
- C-APR-001 不符：说明里写批复有效期与计划提款日。
- C-APR-003 不符：写出可用额度（授信额度 − 已用额度）与本次提款金额。
- C-APR-002（cond_close）：跟随其他检查项的条件，结论随该项；判定器判断的条件，置信度不足时升级，question 写成“批复要求‘…’，现有材料中 …，是否视为已落实？”

## 变更记录
- 0.1.0：提供初始方法；真实模型指标未测。
- 0.2.0：适配 25 工具与本地证据、人工确认边界；仅完成静态校验，真实模型指标未测。
