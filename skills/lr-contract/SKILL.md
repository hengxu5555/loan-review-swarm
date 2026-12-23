---
name: lr-contract
description: 合同一致性、版本比对与签章审查细则。运行 C-CON-001~005 与 C-DATE-002，判断签署版条款差异是否实质、识别录入错误、写说明时使用。
version: 0.2.0
tags: [loan-review, contract]
allowed_tools: [case_overview, doc_read, doc_search, fields_get, seal_inspect, checks_list, checks_run, semantic_judge, findings_list, finding_detail, finding_annotate, finding_escalate, policy_search]
---

# 合同审查细则

以下数值、名称、案件号和引用仅为 synthetic 示例，实际操作须替换为本案工具返回。

## 0. 开始与恢复
- 不确定进度时，先 `case_overview`，再 `findings_list(owner="contract_reviewer")`；已有结论且事实未变的检查不要重跑，已写过说明的结论不要重复写。
- 你的工具列表里这些工具带前缀 `mcp_lr_`（如 `mcp_lr_checks_run`），本 Skill 写的是去掉前缀的名字。

## 1. 运行顺序
`checks_run(["C-CON-001","C-CON-002","C-CON-003","C-CON-004","C-DATE-002"])` → `semantic_judge("C-CON-005")`。
返回 E_DEPENDENCY 时，按缺失清单向单据录入员发《协议 P3》补录请求，等回复后重跑。

## 2. 先判断是不是录入错误
对 C-CON-001/002/003 的每条不符：
1. `finding_detail` 看 expected、actual 及证据原文。
2. 证据原文显示的值与 actual 不同（例如原文是“伍佰万元”，actual 是 50000000.00）→ 录入错误：
   `finding_annotate(suspect_extraction=true, note="原文 D03:L2.2 为伍佰万元整，录入值多一个 0")`，发补录请求，补录后重跑。
3. 原文与 actual 一致 → 真实不一致，写说明。

## 3. 版本差异是否实质（C-CON-004）
| 实质（保持不符） | 非实质（写说明并升级人工） |
|---|---|
| 金额、币种、利率、期限、还款方式、担保条款、违约责任、提前还款、用途 | 标点、序号、错别字、措辞调整但含义不变 |

说明格式：
“第X条：审批版：‘…’；签署版：‘…’。差异：<一句话>。判断：实质 / 非实质。”

## 4. 签章（C-CON-005）
逐份合同、逐个签章区域说明；presence 只说明可见性，不鉴真、不确认签字身份或法律效力。未配置检测或识别失败时按未知结果逐项保留人工。
- 置信度不足的签章区一律升级，question 写“<文件名>第<页>页‘<标签原文>’处是否已<盖章/签字>？”
- 不要根据“其他地方都盖了”推断这里也盖了。

## 5. 日期逻辑（C-DATE-002）
不符时说明写出违反顺序的两个日期及其来源单据，例如“借款合同签订日 2026-09-05 早于批复日 2026-09-08”。


## 工具调用示例

先用 finding_detail 取得本案原文及 finding_id，再调用 finding_annotate（下列占位符全部替换为工具返回；仅记录说明，不改判）：

```json
{"case_id":"<case_id>","finding_id":"<finding_id>","actor":"contract_reviewer","note":"<原文位置与逐项差异；没有证据的部分写明待核实>","suspect_extraction":false}
```

返回 ok=false 时按 hint 修正；成功后用 finding_detail 确认说明已保存。

## 变更记录
- 0.1.0：提供初始方法；真实模型指标未测。
- 0.2.0：适配 25 工具与本地证据、人工确认边界；仅完成静态校验，真实模型指标未测。
