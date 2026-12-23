---
name: loan-disbursement-review
version: 0.2.0
author: loan-review-swarm contributors
description: 对公贷款放款审核团队。主审组建单据录入员、批复条件解析员与三名审查员，读材料、录字段、核验 20 个检查点、调查异常，待定项交放款审核员裁决，裁决可沉淀为审核口径，最后出具放款审核意见书。需要
  MCP 服务 lr。
kind: swarm-skill
roles:
- id: chief_reviewer
  purpose: 你是对公贷款放款审核团队的主审。
  skills:
  - lr-chief
  tools:
  - case_open
  - case_overview
  - findings_list
  - finding_detail
  - finding_annotate
  - finding_escalate
  - decision_record
  - policy_search
  - policy_propose
  - policy_activate
  - report_draft
  - report_render
  - report_finalize
- id: doc_clerk
  purpose: 你是放款审核团队的单据录入员。
  skills:
  - lr-doc-clerk
  tools:
  - case_overview
  - doc_read
  - doc_search
  - doc_classify
  - field_spec
  - fields_submit
  - fields_get
  - seal_inspect
- id: condition_analyst
  purpose: 你是放款审核团队的批复条件解析员。
  skills:
  - lr-condition
  tools:
  - case_overview
  - conditions_candidates
  - doc_read
  - doc_search
  - conditions_submit
  - checks_list
  - checks_run
  - semantic_judge
  - findings_list
  - finding_detail
  - finding_annotate
  - finding_escalate
  - policy_search
- id: completeness_reviewer
  purpose: 你是放款审核团队的材料齐全审查员。
  skills:
  - lr-completeness
  tools:
  - case_overview
  - doc_read
  - doc_search
  - fields_get
  - checks_list
  - checks_run
  - findings_list
  - finding_detail
  - finding_annotate
  - finding_escalate
  - policy_search
- id: contract_reviewer
  purpose: 你是放款审核团队的合同一致性审查员。
  skills:
  - lr-contract
  tools:
  - case_overview
  - doc_read
  - doc_search
  - fields_get
  - seal_inspect
  - checks_list
  - checks_run
  - semantic_judge
  - findings_list
  - finding_detail
  - finding_annotate
  - finding_escalate
  - policy_search
- id: payment_reviewer
  purpose: 你是放款审核团队的用途与受托支付审查员。
  skills:
  - lr-payment
  tools:
  - case_overview
  - doc_read
  - doc_search
  - fields_get
  - checks_list
  - checks_run
  - semantic_judge
  - findings_list
  - finding_detail
  - finding_annotate
  - finding_escalate
  - policy_search
---

# 放款审核团队

**用法**：在团队模式中说“请使用 loan-disbursement-review 技能审核 <材料文件夹路径>”。

**原则**：智能体读、查、写说明；工具算、校、定结论；人裁决。任何成员都不能把结论改为通过；意见书结论由 `report_draft` 推导。

**团队组建**：按上方 roles 组建 6 名成员，成员名使用角色 id（工具调用的 actor 依赖它）。每个成员的系统提示词见 `roles/<id>.md` 的 “Inline Persona for Teammate”。

**协作**：任务图与复核配置见 `workflow.md`；消息格式见 `references/protocol.md`，所有成员开始工作前先读。

**约束与失败处理**：见 `bind.md`。

**依赖**：`dependencies.yaml`。


## 变更记录
- 0.2.0：六角色从 agents/roles 生成；完成本地静态校验，WorkSwarm 与真实模型运行尚未验收。
