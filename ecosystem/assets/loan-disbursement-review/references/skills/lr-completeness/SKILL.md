---
name: lr-completeness
description: 放款材料齐全与有效性审查细则。运行 C-DOC-001/002/003、排查分错类的材料、写缺件说明时使用。
version: 0.2.0
tags: [loan-review, completeness]
allowed_tools: [case_overview, doc_read, doc_search, fields_get, checks_list, checks_run, findings_list, finding_detail, finding_annotate, finding_escalate, policy_search]
---

# 材料齐全审查细则

以下数值、名称、案件号和引用仅为 synthetic 示例，实际操作须替换为本案工具返回。

## 0. 开始与恢复
- 不确定进度时，先 `case_overview`，再 `findings_list(owner="completeness_reviewer")`；已有结论且事实未变的检查不要重跑，已写过说明的结论不要重复写。
- 你的工具列表里这些工具带前缀 `mcp_lr_`（如 `mcp_lr_checks_run`），本 Skill 写的是去掉前缀的名字。

## 1. 必备材料从哪来
`checks_run` 内部按清单规则（品种 × 支付方式 × 担保方式）和批复条件计算必备材料。你不需要自己列清单，但说明里要写出依据：
- C-DOC-001 的依据写“清单规则：流动资金贷款 + 受托支付 需提供 …”（finding_detail 的 expected 中有）。
- C-DOC-002 的依据写批复条件编号与原文，如“批复条件 K1：放款前须提供股东会决议”。

## 2. 缺件前先排除“分错类”
对每条缺件结论：
1. `doc_search` 用该材料的典型标题搜索（见下表）。
2. 有命中且命中行不在已分类为该类型的单据中 → 很可能夹在别的文件里或被分错类：
   `finding_annotate(suspect_extraction=true, note="在 D04:L5.1 发现‘股东会决议’标题，可能夹在借款合同文件中")`，按《协议 P3》请单据录入员核实；等回复后重新 `checks_run`。
3. 无命中时核对搜索是否完整、是否有未读/识别失败页面；按规则结论写缺件说明。有不可读材料时保留证据缺口并升级，不能仅凭关键词未命中证明材料不存在。

| 材料 | 搜索词 |
|---|---|
| 股东会/董事会决议 | 决议 股东会 董事会 |
| 保证合同 | 保证合同 保证人 |
| 抵押合同 | 抵押合同 抵押人 |
| 发票 | 发票号码 价税合计 |
| 营业执照 | 营业执照 统一社会信用代码 |
| 受托支付申请书 | 受托支付 收款人 |

## 3. 缺件说明的写法
“缺少<材料>。依据：<清单规则或批复条件>。<具体待补材料及其与当前条件的关系>；补件后需重跑相关检查，放款结论以完整 report_draft 为准。”

## 4. 材料有效性（C-DOC-003）
- 营业执照过期：写出营业期限截止日与审核基准日。
- 决议日期晚于借款合同签订日、或决议未同意借款：写出两处日期或决议原文。


## 工具调用示例

先用 finding_detail 取得本案原文及 finding_id，再调用 finding_annotate（下列占位符全部替换为工具返回；仅记录说明，不改判）：

```json
{"case_id":"<case_id>","finding_id":"<finding_id>","actor":"completeness_reviewer","note":"<原文位置与逐项差异；没有证据的部分写明待核实>","suspect_extraction":false}
```

返回 ok=false 时按 hint 修正；成功后用 finding_detail 确认说明已保存。

## 变更记录
- 0.1.0：提供初始方法；真实模型指标未测。
- 0.2.0：适配 25 工具与本地证据、人工确认边界；仅完成静态校验，真实模型指标未测。
