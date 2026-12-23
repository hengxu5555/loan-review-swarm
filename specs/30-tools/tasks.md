# 30 工具 · 任务

> 2026-11-03：实现、离线验证和外部验收的最新分项状态见 [本地交付说明](../../docs/17-local-delivery.md)。下列任务包含真实模型、原生宿主或质量门槛时，保留未勾选；代码存在或单元测试通过不等于整项验收完成。

前置：SYS-T1。每个任务先写测试。测试夹具用 `datagen` 生成的 dev-001（全合规）与 dev-002（收款人不一致）。

- [ ] **TL-T1 契约补齐**
  - 文件：`schemas/common.py`（Evidence 增加 `ref: str`，如 `D03:L2.2`）、`schemas/finding.py`（CheckSpec 增加 `needs`）、`schemas/tool_io.py`（新建：25 个工具的入参/出参 Pydantic 模型）
  - 测试：`tests/unit/test_schemas_invariants.py`
  - 验证：`make test`
  - 需求：TL-R5.5、TL-R6.4

- [ ] **TL-T2 存储层**
  - 文件：`store/db.py`、`store/models.py`（第 5 节全部表）、`store/repo.py`
  - 测试：`tests/unit/test_repo.py`：finding 只追加；当前结论视图排除 superseded；并发写（两个线程）不丢数据
  - 需求：宪章 1.5

- [ ] **TL-T3 立案**
  - 文件：`docs/ingest.py`
  - 测试：`tests/unit/test_ingest.py`：编号顺序、重复立案同号、扫描页识别、路径越界拒绝
  - 需求：TL-R1.1–1.3

- [ ] **TL-T4 行构造与读取**
  - 文件：`docs/lines.py`、`docs/reader.py`
  - 测试：`tests/unit/test_lines.py`：对 dev-001 借款合同第 2 页做快照；表格行含 ` | `；行号稳定；6000 字符截断
  - 需求：TL-R2.1、2.3、2.4

- [ ] **TL-T5 扫描页 OCR**
  - 文件：`docs/ocr.py`
  - 测试：`tests/unit/test_ocr_cache.py`（用假模型客户端验证缓存命中，不调真实模型）
  - 验证：`python -m loanreview.docs.ocr --demo data/dev/dev-003/docs/<扫描件>.pdf` 人工看转写
  - 需求：TL-R2.2

- [ ] **TL-T6 归一化与原文佐证**
  - 文件：`fields/normalize.py`、`fields/grounding.py`、`fields/spec.py`、`fields/specs/*.yaml`（10 类单据，按 field-specs.md）
  - 测试：`tests/unit/test_normalize.py`（hypothesis：随机金额 → 大写 → 解析回原值）、`tests/unit/test_grounding.py`（每种类型：接受 / 拒收 / 冲突 / null 带 note）
  - 需求：TL-R3.1–3.5

- [ ] **TL-T7 签章检测**
  - 文件：`docs/seals.py`
  - 测试：`tests/unit/test_seals.py`：dev-001 借款合同三处签章 present=true；dev-0xx（缺章缺陷）对应区域 present=false
  - 需求：checks.md C-CON-005

- [ ] **TL-T8 装配事实**
  - 文件：`fields/assemble.py`
  - 测试：用 dev-001 的 `facts_truth.json` 构造全部字段提交 → `build_facts` 结果与 truth 一致；facts_hash 稳定
  - 需求：TL-R5.3

- [ ] **TL-T9 规则：G1、G2**
  - 文件：`rules/approval.py`、`rules/completeness.py`、`rules/requirements.yaml`、`rules/requirements.py`
  - 测试：每项四类用例
  - 验证：`python -m evals.run_rules_only --split dev --checks G1,G2`
  - 需求：checks.md

- [ ] **TL-T10 规则：G3、G5**
  - 文件：`rules/contract.py`、`rules/clauses.py`、`rules/dates.py`
  - 测试：每项四类用例；C-CON-004 只改标点不报
  - 验证：同上 `--checks G3,G5`

- [ ] **TL-T11 规则：G4**
  - 文件：`rules/payment.py`（补齐 C-USE-003/006/007）
  - 验证：同上 `--checks G4`

- [ ] **TL-T12 审核引擎**
  - 文件：`review/engine.py`（run_checks / run_semantic / dependency_gaps / 幂等写入）
  - 测试：`tests/unit/test_engine.py`：依赖缺失返回清单；重复运行不新增行
  - 需求：TL-R5.2、5.3

- [ ] **TL-T13 语义判定器**
  - 文件：`judge/specs.py`、`judge/judge.py`、`judge/prompts/{C-APR-002,C-USE-001,C-USE-002,C-USE-005}.md`
  - 测试：`tests/unit/test_judge.py`（假模型：预判相等不调模型；低置信 → needs_human；缓存命中）
  - 验证：`python -m evals.run_rules_only --split dev --checks semantic`，语义项误放行 0
  - 需求：TL-R5.4

- [ ] **TL-T14 意见书**
  - 文件：`report/verdict.py`、`report/render.py`、`report/templates/report.md.j2`
  - 测试：`tests/unit/test_report.py`：verdict 与 derive_verdict 一致；有 needs_human 时 escalate；finalize 拒绝
  - 需求：TL-R8

- [ ] **TL-T15 MCP 服务与护栏**
  - 文件：`mcp_server/server.py`（`build_server(role)`；25 个工具，描述原文照 design.md 3 节）、`mcp_server/app.py`（角色端点）、`mcp_server/envelope.py`、`mcp_server/guards.py`、`mcp_server/__main__.py`
  - 测试：`tests/integration/test_mcp.py`（FastMCP 内存客户端）：权限矩阵逐格；E_* 错误码；返回体积 ≤ 6000；审计记录；`tests/integration/test_role_endpoints.py`：6 个角色端点的工具列表 = 角色卡 tools，actor 与端点不一致返回 E_ACTOR；`tests/unit/test_role_tools.py`
  - 验证：`python -m loanreview.mcp_server --transport http --port 8765` 后，用 `scripts/mcp_smoke.py` 依次调用 case_open → doc_read → field_spec
  - 需求：TL-R1~R9

- [ ] **TL-T16 工具描述评审**
  - 文件：`evals/cases/tool_use/*.yaml`（每个工具 2 条“给定场景，期望调用哪个工具与参数”的用例）
  - 验证：`python -m evals.tool_choice`（让模型只看工具描述做选择，正确率 ≥ 90%）
  - 说明：工具描述就是提示词，这一步检验它们是否足够清楚
