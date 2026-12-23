# Workflow

## Overview

```mermaid
flowchart LR
  S([审核案件]) --> C[cond 批复条件解析员]
  C --> D[docs 材料齐全审查员]
  S --> K[contract 合同一致性审查员]
  S --> P[payment 用途与受托支付审查员]
  D & K & P --> G{有待裁决项?}
  G -- 是 --> H[主审升级给放款审核员]
  H --> R[主审 report_draft / report_render]
  G -- 否 --> R
```

## Detailed Steps

1. 主审调用 `case_overview`，用一次 `create_task` 创建 cond / docs / contract / payment 四个任务（docs 依赖 cond），每个任务挂 verifier，payment 另挂 challenger。
2. 批复条件解析员：`conditions_get` → 拆分条件 → `conditions_save` → `rules_run(C-APR-001, C-APR-003)` → `semantic_judge(C-APR-002)`。
3. 其余审查员：`checks_list(owner)` → `rules_run` → `semantic_judge`（如有）→ 对每条异常 `evidence_get` 调查 → `findings_annotate` 或 `findings_escalate` → `member_complete_task`。
4. 复核方核对证据与结论；不通过则打回返工，最多 2 轮，超限升级主审。
5. 主审 `findings_list(only_open=true)`；有待裁决项则 `send_message` 给放款审核员，等待“裁决完成”。
6. 主审 `report_draft` 写摘要 → `report_render` → 回复结论与待补材料。

## Acceptance Criteria

- 20 个检查项均有当前结论，且每条 fail / warn 都有证据或期望值。
- 不存在由成员或主审直接写出的 pass。
- 意见书结论与 `derive_verdict` 结果一致。
- 待补材料清单与 G2 缺件结论一一对应。
