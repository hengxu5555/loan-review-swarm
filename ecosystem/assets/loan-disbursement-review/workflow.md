# Workflow

## Overview

```mermaid
flowchart LR
  O([审核 路径]) --> CO[主审 case_open]
  CO --> D[docs<br/>doc_clerk<br/>verifier]
  D --> C[cond<br/>condition_analyst<br/>verifier]
  C --> M[completeness<br/>completeness_reviewer<br/>verifier]
  D --> K[contract<br/>contract_reviewer<br/>verifier]
  D --> P[payment<br/>payment_reviewer<br/>verifier + challenger]
  M & K & P --> CC[cond_close<br/>condition_analyst]
  CC --> H{有待人工项?}
  H -- 是 --> U[主审向放款审核员发待裁决清单<br/>decision_record 逐条确认]
  U --> R[report_draft → report_render]
  H -- 否 --> R
  R --> F[审核员确认 → report_finalize]
```

## Detailed Steps

1. 主审：`case_open(path)`，告知审核员文件数与页数。
2. 主审：`view_task` → 一次 `create_task` 创建 6 个任务（完整 JSON 见 Skill `lr-chief` 第 1 节）→ `view_task` 复查 → 开工。
3. doc_clerk 完成 docs：全部单据分类、字段录入、合同签章检查；verifier 抽查。
4. condition_analyst 完成 cond：条件拆解与 C-APR-001/003。
5. completeness_reviewer、contract_reviewer、payment_reviewer 并行完成各自任务；发现录入错误时按协议 P3 请 doc_clerk 补录后重跑。
6. condition_analyst 完成 cond_close：C-APR-002。
7. 主审 `findings_list(open_only=true)`；以完整人工队列（含仍为 fail 的升级项）为准，有待办 → 按协议 P5 一次性发给审核员；收到裁决按 P6 复述后逐条 `decision_record`（弹窗确认）；需要沉淀的走 `policy_propose` → `policy_activate`（弹窗确认）。
8. 主审 `report_draft` → `report_render` → 回复结论、问题、待补材料、路径 → 审核员确认后 `report_finalize`（弹窗确认）。

## Acceptance Criteria

- 20 个检查项均有当前结论；每条不符或提示都有证据与成员说明。
- 不存在由智能体自行改写的“通过”；所有人工裁决都经运行时逐次真实确认。
- 复核失败升级不冒充成功；签章未知逐项保留人工。
- 上述为验收标准，静态资产生成不代表真实模型已达标。
- 意见书结论与 `report_draft` 返回一致；待补材料与 G2 缺件结论一一对应。
