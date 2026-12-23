---
name: loan-disbursement-review
version: 0.1.0
author: Loan Review Synthetic Demo
description: 对公贷款放款审核蜂群。主审编排四名审查员分别核验批复条件、材料齐全、合同一致性、用途与受托支付，框架复核把关，待定项交放款审核员裁决，裁决可沉淀为审核口径。需要配合 MCP 服务 loan-review 使用。
kind: team-skill
roles:
  - id: chief_reviewer
    purpose: 编排审核任务、升级待裁决项、起草意见书摘要；不判断检查项结论
    skills: [lr-chief]
    tools: [case_overview, findings_list, findings_escalate, decisions_list, report_draft, report_render]
  - id: condition_analyst
    purpose: 将授信批复的放款前提条件结构化，完成 G1 批复条件检查
    skills: [lr-conditions]
    tools: [case_overview, checks_list, conditions_get, conditions_save, rules_run, semantic_judge, evidence_get, doc_get_text, findings_annotate, findings_escalate, policy_search]
  - id: completeness_reviewer
    purpose: 核对材料是否齐全有效，完成 G2 检查
    skills: [lr-completeness]
    tools: [case_overview, checks_list, rules_run, evidence_get, doc_get_text, findings_annotate, findings_escalate, policy_search]
  - id: contract_reviewer
    purpose: 核对合同与批复一致性、版本差异与签章，完成 G3 与 C-DATE-002
    skills: [lr-contract]
    tools: [case_overview, checks_list, rules_run, semantic_judge, evidence_get, doc_get_text, findings_annotate, findings_escalate, policy_search]
  - id: payment_reviewer
    purpose: 核对贷款用途、发票、交易合同与受托支付收款人，完成 G4 与 C-DATE-001
    skills: [lr-payment]
    tools: [case_overview, checks_list, rules_run, semantic_judge, evidence_get, doc_get_text, findings_annotate, findings_escalate, policy_search]
---

# 放款审核蜂群

规则判、模型查、人裁决：确定性检查由 MCP 工具里的规则引擎完成，成员负责调查异常、补充说明、升级人工；
意见书结论由 `report_draft` 按固定规则推导，任何成员都不能把结论改为通过。

- 角色定义：`roles/*.md`
- 流程与验收：`workflow.md`
- 约束与失败处理：`bind.md`
- 依赖：`dependencies.yaml`
- 角色操作包：`../lr-chief/`、`../lr-conditions/`、`../lr-completeness/`、`../lr-contract/`、`../lr-payment/`

角色文件为维护者编写的基线规范；经验建议必须人工批准后才能进入后续运行快照，不能自行修改规范、规则或结论。已验证的 E1–E6 演进使用显式模拟人审和政策审批，不代表 SDK Skill 自动学习质量已经验证。
