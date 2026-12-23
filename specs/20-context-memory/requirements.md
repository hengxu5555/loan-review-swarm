# 20 上下文与记忆 · 需求

## CTX-R1 上下文预算
1. 在 dev 集上，各角色单次模型调用的输入 token 峰值应不超过：doc_clerk 60k、审查员 40k、condition_analyst 30k、主审 40k（评测器从轨迹统计）。
2. 审查员不应对任何单据连续读取超过 4 页（轨迹中统计 `doc_read` 页数）。
3. doc_clerk 应按单据逐份完成（读 → 分类 → 录入），不得在开始录入前读完全部单据。

## CTX-R2 状态恢复
1. 当上下文被压缩后，智能体应通过 `case_overview` 或 `findings_list` 恢复进度，不重复已完成的工作（评测：注入一次强制压缩，统计重复的 `fields_submit` 与 `checks_run` 调用应为 0 条新结论）。

## CTX-R3 审核口径
1. 口径只能由人工裁决（`promote_to_policy=true`）发起，经 `policy_propose` 起草，经 `policy_activate`（ask）生效。
2. 口径条件必须包含 ≥ 2 个谓词并同时约束被比对的两侧；路径必须在白名单内。
3. 生效口径应在之后每次 `checks_run` / `semantic_judge` 中自动叠加，结论 message 以“依据审核口径 P-xxxx：”开头。
4. 当口径目标检查项不可放宽（BLOCKER）时，放宽方向的口径不得生效。
5. 当多条口径对同一结论给出冲突效果时，结论应为 needs_human。
6. 起草时应返回在 dev 历史案件上的干跑影响清单。

## CTX-R4 Skill 经验
1. Skill 经验保存前需人工批准。
2. 经验只影响智能体的方法与表述，不得改变工具产出的结论。

## CTX-R5 演进效果
1. 按 E1→E6 顺序运行 evolution 集时，每笔待人工项数应单调不增，E6 为 0。
2. E5 不得被任何口径改判为通过。
