# 20 上下文与记忆 · 任务

> 2026-11-03：实现、离线验证和外部验收的最新分项状态见 [本地交付说明](../../docs/17-local-delivery.md)。下列任务包含真实模型、原生宿主或质量门槛时，保留未勾选；代码存在或单元测试通过不等于整项验收完成。

- [ ] **CTX-T1 口径求值器**
  - 文件：`policy/paths.py`、`policy/evaluator.py`
  - 测试：`tests/unit/test_policy_eval.py`（每种运算、`[*]` 展开、路径不存在、类型转换；hypothesis 随机值）；行覆盖 100%
  - 需求：CTX-R3.2

- [ ] **CTX-T2 口径叠加与存储**
  - 文件：`policy/apply.py`、`policy/store.py`（propose / activate / retire / new_version / active / version）
  - 测试：`tests/unit/test_policy_apply.py`：BLOCKER 放宽被拒；冲突 → needs_human；命中写 policy_hit
  - 需求：CTX-R3.3–3.5

- [ ] **CTX-T3 口径提案**
  - 文件：`policy/proposer.py`、`policy/prompts/propose.md`
  - 测试：假模型返回越界路径 → 拒绝；单谓词 → 拒绝；干跑列出变化
  - 验证：在 evolution 集 E1 上生成 P-0001 草案，人工检查条件是否足够窄
  - 需求：CTX-R3.1、3.6

- [ ] **CTX-T4 上下文预算统计**
  - 文件：`evals/graders/context.py`（从轨迹统计每次调用输入 token 峰值、doc_read 页数、单据处理顺序）
  - 验证：`make eval SPLIT=dev` 报告中出现“上下文”一节
  - 需求：CTX-R1

- [ ] **CTX-T5 压缩恢复评测**
  - 文件：`evals/cases/agent/compression/*.yaml`、`harness/inject.py`（在指定轮次触发强制压缩）
  - 验证：重复工作计数为 0
  - 需求：CTX-R2

- [ ] **CTX-T6 演进集评测**
  - 文件：`evals/evolution.py`（按 E1→E6 顺序运行；E1、E4 由模拟审核员给出“改判通过 + 沉淀为口径”）
  - 验证：`make eval-evolution` 报告每笔待人工项数曲线与 E5 结论
  - 需求：CTX-R5
