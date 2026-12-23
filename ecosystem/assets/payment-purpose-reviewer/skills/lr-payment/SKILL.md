---
name: lr-payment
description: 贷款用途与受托支付审查细则。核对用途一致、发票品名匹配、支付金额覆盖、收款人一致、收款方主营业务、发票重复使用、受托支付门槛、交易与发票日期时使用。
version: 0.2.0
tags: [loan-review, payment]
allowed_tools: [case_overview, doc_read, doc_search, fields_get, checks_list, checks_run, semantic_judge, findings_list, finding_detail, finding_annotate, finding_escalate, policy_search]
---

# 用途与受托支付审查细则

以下数值、名称、案件号和引用仅为 synthetic 示例，实际操作须替换为本案工具返回。

## 0. 开始与恢复
- 不确定进度时，先 `case_overview`，再 `findings_list(owner="payment_reviewer")`；已有结论且事实未变的检查不要重跑，已写过说明的结论不要重复写。
- 你的工具列表里这些工具带前缀 `mcp_lr_`（如 `mcp_lr_checks_run`），本 Skill 写的是去掉前缀的名字。

## 1. 运行顺序
1. `policy_search("C-USE-002")`、`policy_search("C-USE-005")`：记下生效口径编号，写说明时引用。
2. `checks_run(["C-USE-003","C-USE-004","C-USE-006","C-USE-007","C-DATE-001"])`
3. `semantic_judge` 依次：C-USE-001、C-USE-002、C-USE-005

## 2. 各项调查要点
**C-USE-004 收款人不一致**
- 规则已做名称归一化（括号、空格），仍不一致即为实质不一致。
- 名称不同但账号一致：先对照各单据原文。只有原文与已录值不同才标注疑似录入错误；账号相同不能据此消除主体不一致。
- 说明写出三方名称：受托支付收款人、交易合同卖方、发票销售方。

**C-USE-003 金额覆盖**：说明写出三个数——受托支付金额、交易合同未付金额（合同金额 − 已付）、发票价税合计。

**C-USE-006 发票重复使用**：结论不可升级规避；说明写出发票号与已使用该发票的案件号。

**C-USE-002 发票品名匹配**（判定器结论 + 你的依据）
- 写出品名所属类别（见 `references/item-categories.md`）及与交易标的、贷款用途的关系：
  “品名‘热轧卷板’属钢材类原材料；交易标的为钢材；贷款用途为原材料采购，三者一致。”
- 判定器给 needs_human 时，question 写成“发票品名‘…’与交易标的‘…’、贷款用途‘…’是否视为匹配？”

**C-USE-005 主营业务**：引用经营范围中最相关的一段原文；经营范围只写“金属材料销售”而标的是“钢材”时，判定器可能拿不准，按工具结果保留待人工；说明两段原文与拟核对关系，不把常识归类当作已获批准口径。

**C-USE-001 用途一致**：三处用途原文都写进说明。

## 3. 写给挑战者看的依据
你的语义通过结论会被挑战者追问。依据要具体到类别与对应关系，不写“基本一致”“大致相符”这类话。


## 工具调用示例

先用 finding_detail 取得本案原文及 finding_id，再调用 finding_annotate（下列占位符全部替换为工具返回；仅记录说明，不改判）：

```json
{"case_id":"<case_id>","finding_id":"<finding_id>","actor":"payment_reviewer","note":"<原文位置与逐项差异；没有证据的部分写明待核实>","suspect_extraction":false}
```

返回 ok=false 时按 hint 修正；成功后用 finding_detail 确认说明已保存。

## 变更记录
- 0.1.0：提供初始方法；真实模型指标未测。
- 0.2.0：适配 25 工具与本地证据、人工确认边界；仅完成静态校验，真实模型指标未测。
