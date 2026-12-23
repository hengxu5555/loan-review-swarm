# 60 评测 · 任务

> 2026-11-03：实现、离线验证和外部验收的最新分项状态见 [本地交付说明](../../docs/17-local-delivery.md)。下列任务包含真实模型、原生宿主或质量门槛时，保留未勾选；代码存在或单元测试通过不等于整项验收完成。

前置：SYS-T1（仓库骨架）。EVL-T1~T4 在第 0 周与 ORC-T1 并行完成；其余在第 3 周。

- [ ] **EVL-T1 虚构名称与业务事实**
  - 文件：`datagen/names.py`、`datagen/templates.py`、`datagen/truth.py`、`datagen/blacklist.txt`（常见企业名，用于排除）
  - 测试：`tests/unit/test_names.py`：1000 个公司名无黑名单命中；USCC 全部 18 位且校验位错误；发票号前缀 `00000`；账号前缀 `000000`；`tests/unit/test_truth.py`：每个模板生成的事实在规则意义上完全合规（金额、日期、名称互相一致）
  - 需求：EVL-R1.3

- [ ] **EVL-T2 单据渲染**
  - 文件：`datagen/render/base.py`、`datagen/render/<doc_type>_{a,b}.py`（10 类 × 2 套）、`datagen/render/seal.py`
  - 测试：`tests/unit/test_render.py`：每类单据两套版式都能渲染；pdfplumber 读回的文本包含所有字段值；每页有水印；`render_log` 中每个字段的 line_text 能在对应页文本中找到
  - 验证：`python -m datagen.build --split dev --only dev-001 --out /tmp/x` 后人工打开 PDF 看版式
  - 需求：EVL-R1.1、1.4

- [ ] **EVL-T3 缺陷、陷阱与扫描化**
  - 文件：`datagen/defects.py`（20 个缺陷）、`datagen/traps.py`（6 个陷阱）、`datagen/scan.py`
  - 测试：`tests/unit/test_defects.py`：缺陷覆盖 20 个检查项；每个缺陷只改声明的单据；与 `checks.md` 的“覆盖的合成缺陷”列一致；`tests/unit/test_scan.py`：扫描页无文本层；同种子输出字节一致
  - 需求：EVL-R1.4–1.5

- [ ] **EVL-T4 答案与数据集构建**
  - 文件：`datagen/ground_truth.py`、`datagen/build.py`、`datagen/scenarios/dev.yaml`、`datagen/scenarios/evolution.yaml`、`schemas/report.py`（GroundTruth 扩展：review_date、traps、expected_conditions、expected_missing_docs、officer_answers、ExpectedFinding.human_ok）
  - 测试：`tests/unit/test_ground_truth.py`：每笔 20 项都有期望结论；期望 verdict 与 `derive_verdict(期望结论)` 一致；`tests/integration/test_datagen_repro.py`：生成两次 sha256 一致
  - 验证：`make data`（只生成 dev 与 evolution）→ 26 笔
  - 需求：EVL-R1.2、1.5–1.6

- [ ] **EVL-T5 全团队评测运行器**
  - 文件：`evals/run.py`、`evals/export_state.py`（MCP 状态库 → final_state.json）
  - 验证：`make eval SPLIT=dev CASES=dev-001,dev-002` 产出两笔的运行目录与指标行
  - 依赖：ORC-T7
  - 需求：EVL-R3.1、3.3

- [ ] **EVL-T6 结果类评分器**
  - 文件：`evals/graders/outcome.py`、`extraction.py`、`evidence.py`、`conditions.py`
  - 测试：`tests/unit/test_graders_outcome.py` 等：用手写的 final_state + ground_truth 夹具覆盖每个指标的边界（needs_human 计入召回、human_ok 不计入多余、BLOCKER 误放行判定）
  - 需求：EVL-R4.1–4.2

- [ ] **EVL-T7 过程类评分器**
  - 文件：`evals/graders/trajectory.py`（含 `check_task_graph`）、`hitl.py`、`protocol.py`（P1/P2/P3/P5 正则）、`context.py`
  - 测试：用 `tests/fixtures/trajectory_sample.jsonl`（手写 60 行）覆盖越权、重复工作、P5 计数、协议违规
  - 需求：EVL-R4.1、ORC-R1、ORC-R3、CTX-R1

- [ ] **EVL-T8 报告、基线与门槛**
  - 文件：`evals/report.py`、`evals/baseline.json`、Makefile 目标 `eval`、`accept-baseline`
  - 测试：`tests/unit/test_report_gate.py`：三种失败条件各一例退出码非零
  - 需求：EVL-R3.2、3.4、EVL-R5.1

- [ ] **EVL-T9 说明质量评分器与校准**
  - 文件：`evals/graders/explanation.py`、`evals/graders/prompts/explanation.md`、`evals/calibration/notes_labeled.jsonl`（20 条人工标注）
  - 验证：`python -m evals.graders.explanation --calibrate` 输出加权 Kappa ≥ 0.6
  - 需求：EVL-R4.3

- [ ] **EVL-T10 单智能体评测**
  - 文件：`evals/run_agent.py`、`evals/cases/agent/<role>/*.yaml`（每个角色 ≥ 4 条，对应 AGT-R 的验收标准）
  - 验证：`make eval-agent AGENT=payment_reviewer SPLIT=dev`
  - 依赖：ORC-T8
  - 需求：EVL-R5.2

- [ ] **EVL-T11 规则上限评测**
  - 文件：`evals/run_rules_only.py`
  - 验证：`make eval-rules SPLIT=dev` 结论准确率 100%、BLOCKER 误放行 0
  - 依赖：TL-T12、TL-T13
  - 需求：EVL-R5.1

- [ ] **EVL-T12 最终评测与守卫**
  - 文件：`evals/final.py`、`datagen/scenarios/test.yaml`、Makefile 目标 `data-test`、`eval-final`、`tests/unit/test_no_test_leak.py`
  - 测试：守卫逻辑（.opened 存在时拒绝）；`evals/` 以外无 `data/test` 字符串
  - 执行：12/19 冻结后运行一次，报告入库 `evals/reports/final/`
  - 需求：EVL-R2

说明：L2 工具描述评测见 TL-T16；L5 演进评测见 CTX-T6。
