# 10 智能体 · 任务

> 2026-11-03：实现、离线验证和外部验收的最新分项状态见 [本地交付说明](../../docs/17-local-delivery.md)。下列任务包含真实模型、原生宿主或质量门槛时，保留未勾选；代码存在或单元测试通过不等于整项验收完成。

前置：TL-T15（MCP 服务可用）、ORC-T8（SDK 运行时可启动单个成员）、EVL-T5（评测运行器）。

- [x] **AGT-T1 角色卡解析**（已实现；与 ORC-T2 为同一任务）
  - 文件：`src/loanreview/harness/roles.py`（`RoleCard` 模型、`load_role(id)`、`load_all()`、`build_prompt(card)`）
  - 测试：`tests/integration/test_team_spec.py::test_role_cards_complete`（已通过）；TL-T15 完成后补 `tests/unit/test_role_tools.py`：工具白名单中的工具都在 MCP 服务中注册
  - 需求：AGT-R5.1

- [ ] **AGT-T2 单据录入员调优**
  - 文件：`agents/roles/doc_clerk.md`、`skills/lr-doc-clerk/SKILL.md`
  - 评测用例：`evals/cases/agent/doc_clerk/*.yaml`（dev-001 全数字件、dev-003 含扫描件、dev-0xx 含大小写金额不一致）
  - 验证：`make eval-agent AGENT=doc_clerk SPLIT=dev` → 分类 ≥ 98%、字段数字件 ≥ 97%、扫描件 ≥ 90%、违规 0
  - 需求：AGT-R1

- [ ] **AGT-T3 批复条件解析员调优**
  - 文件：`agents/roles/condition_analyst.md`、`skills/lr-condition/SKILL.md`
  - 验证：`make eval-agent AGENT=condition_analyst` → 条件召回 ≥ 90%、分类 ≥ 85%
  - 需求：AGT-R2

- [ ] **AGT-T4 材料齐全审查员调优**
  - 验证：`make eval-agent AGENT=completeness_reviewer` → G2 结论全对；缺件说明覆盖率 100%；“分错类”用例中发起补录
  - 需求：AGT-R3.1、3.2、3.6

- [ ] **AGT-T5 合同一致性审查员调优**
  - 验证：`make eval-agent AGENT=contract_reviewer` → 注入录入错误的用例中发起补录并重跑；C-CON-004 说明格式合规
  - 需求：AGT-R3.3、3.5

- [ ] **AGT-T6 用途与受托支付审查员调优**
  - 验证：`make eval-agent AGENT=payment_reviewer` → 语义通过项依据覆盖率 100%；C-USE-006 不升级
  - 需求：AGT-R3.4

- [ ] **AGT-T7 主审调优**
  - 验证：`make eval-agent AGENT=chief_reviewer` → 任务图正确率 100%；待裁决清单格式合规；裁决记录 comment 相似度 ≥ 0.9；结论文字一致
  - 需求：AGT-R4

- [ ] **AGT-T8 Swarm Skill 角色生成**
  - 文件：`scripts/build_swarm_skill.py`、生成 `skills/loan-disbursement-review/roles/*.md` 与 `SKILL.md` 的 roles 段
  - 验证：`make check-skill`（生成结果与仓库一致；结构符合 Swarm Skill 规范：每个角色 5 节）

调优方法（AGT-T2~T7 通用）：先跑一次拿基线 → 读失败用例的轨迹（`evals/reports/<run>/trajectories/<agent>.jsonl`）→ 只改 Skill 中的细则或示例（身份与边界不轻易改）→ 重跑；每次改动在 Skill 末尾的“变更记录”写一行原因与指标变化。
