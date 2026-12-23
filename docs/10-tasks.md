# 10 任务拆解

用法：AI 编码代理每次只领一个任务。开工前读 `AGENTS.md` 和该任务“读”一栏列出的文档；完成后逐条跑“验收”，全部通过再提交。
任务按依赖排序；同一周内无依赖关系的任务可以并行。规模：S ≈ 半天，M ≈ 1 天，L ≈ 2 天（按 AI 辅助开发估算）。

排期对应：DEMO 开发六周（原定 11/15–12/25，若官方顺延则整体平移）。T03 合成数据可提前做。

---

## 第 1 周：地基（契约、数据、文档理解）

### T01 仓库脚手架 · S
- 依赖：无
- 读：01 架构 1.7–1.8、09 合规 9.1
- 写：`pyproject.toml`（Python 3.11，`openjiuwen==0.1.19.post2`、`opentelemetry-exporter-otlp`、fastapi、uvicorn、sse-starlette、pydantic-settings、pypdfium2、reportlab、faker、pillow、jinja2；dev：pytest、pytest-asyncio、hypothesis、ruff、mypy、detect-secrets）、`Makefile`、`.env.example`、`src/loanreview/config.py`、`LICENSE`（Apache-2.0）、`README.md` 七节骨架、`.pre-commit-config.yaml`（ruff、detect-secrets、forbidden-terms）
- 验收：`uv sync` 成功；`make test` 跑通现有 `tests/unit`；缺少必填环境变量时 `python -c "from loanreview.config import settings"` 报出缺失项名称

### T02 契约与存储 · M
- 依赖：T01
- 读：02 契约全文
- 写：`schemas/`（已给出，补测试）、`store/models.py`（02 章 2.3 全部表）、`store/db.py`、`store/case_repo.py`（含 `transition`）、`store/finding_repo.py`（只追加 + “当前结论”查询）
- 验收：`tests/unit/test_schemas_invariants.py` 覆盖 02 章 2.2 的 8 条不变量；`tests/unit/test_case_transitions.py` 覆盖全部合法/非法迁移；`mypy --strict src/loanreview/schemas` 通过

### T03 合成数据生成器 · L
- 依赖：T02
- 读：07 数据与评测 7.1–7.2；03 检查项“覆盖的合成缺陷”列
- 写：`datagen/`（模板、缺陷库、渲染器、`generate.py`）、`datagen/scenarios/{dev,test,evolution}.yaml`、`datagen/fonts/README.md`（字体下载说明，不入库字体文件也可）
- 验收：`make datagen` 生成 36 笔；同一 seed 重复生成文件 sha256 完全一致；每个 `ground_truth.json` 通过 `GroundTruth` 校验；每类缺陷至少出现一次；随机抽 3 个 PDF 人工打开检查水印、版式、印章
- 备注：收到你提供的脱敏表头后再跑 `headers_to_specs.py`，调整渲染模板的字段标签

### T04 解析层 · M
- 依赖：T02
- 读：02 契约 2.2 第 2 条（坐标）
- 写：`parsing/pdf_text.py`（pdfplumber `extract_words` → `TextBlock`，合并成行）、`parsing/coords.py`、`parsing/render.py`（pypdfium2 渲染页图，缓存到 `var/pages/`）、`parsing/ocr.py`（接口 + 默认空实现；可选接 PaddleOCR 或视觉模型）
- 验收：坐标单测（左下原点转换、旋转页）；对 dev-001 借款合同第 1 页生成文本块快照测试；扫描页被识别为 `source="ocr"` 或标记为需 OCR

### T05 单据分类 · S
- 依赖：T04
- 写：`ingest/loader.py`、`ingest/classifier.py`（标题关键词与版式规则优先；规则不确定时调 LLM，输出 DocType + 置信度）
- 验收：`make eval-classify SPLIT=dev` 准确率 ≥ 98%

### T06 字段抽取与事实组装 · L
- 依赖：T05
- 读：02 契约 2.4；`schemas/facts.py`
- 写：`extraction/specs/*.yaml`（全部 11 类单据）、`extraction/rule_extractor.py`（锚点词 + 正则 + 版式）、`extraction/llm_extractor.py`（`call_structured` + 缓存）、`extraction/normalizers.py`（`cn_amount_to_decimal`、日期、机构名、账号）、`extraction/seals.py`（签章检测：版式定位签章区 + 红色像素占比，置信度不足时可选视觉模型）、`extraction/assemble.py`（ExtractedField → CaseFacts，挂证据）、`llm/structured.py`
- 验收：`make eval-extract SPLIT=dev` 数字件字段准确率 ≥ 97%、扫描件 ≥ 90%；同一文件二次运行命中缓存且结果一致；`hypothesis` 测试 `cn_amount_to_decimal`

---

## 第 2 周：审核内核与基线

### T07 规则引擎框架 · S
- 依赖：T06
- 读：03 检查项 3.1、3.3、3.4；`rules/registry.py`、`rules/payment.py`（参考实现）
- 写：`review/engine.py`（`run_deterministic`、`run_semantic`、结果写库）、`rules/requirements.yaml`、`tests/unit/test_catalog_sync.py`
- 验收：目录同步测试通过（03 表格与注册表一致；未实现项允许以 `pytest.mark.xfail` 标注，T12 结束时清零）

### T08 G1 批复条件（确定性部分）· S
- 依赖：T07 ｜ 写：`rules/approval.py`（C-APR-001、C-APR-003）
- 验收：每项 4 类用例；dev 上召回 ≥ 0.95

### T09 G2 材料齐全 · M
- 依赖：T07 ｜ 写：`rules/completeness.py`（C-DOC-001/002/003）
- 验收：同上；缺件 Finding 的 `expected` 写明应提供的材料

### T10 G3 合同一致性与 G5 日期 · L
- 依赖：T07 ｜ 写：`rules/contract.py`（C-CON-001~004）、`rules/dates.py`（C-DATE-001/002）
- 验收：同上；C-CON-004 对“只改标点”的签署版不报 fail

### T11 G4 支付（确定性部分）· M
- 依赖：T07 ｜ 写：`rules/payment.py` 补齐 C-USE-003/006/007
- 验收：同上；C-USE-007 门槛来自配置

### T12 语义与视觉检查 · M
- 依赖：T07
- 写：`semantic/judges.py`（C-APR-002、C-USE-001/002/005；先确定性比对，不等才调 LLM）、`semantic/visual.py`（C-CON-005）、`semantic/prompts/*.md`
- 验收：输出均带置信度；低于阈值为 needs_human；dev 上语义项误放行 = 0

### T13 口径求值与叠加 · M
- 依赖：T07
- 读：06 演进 6.1
- 写：`policy/evaluator.py`、`policy/apply.py`、`policy/store.py`（activate 校验、版本化、冲突检测）、`policy/paths.py`（从 CaseFacts schema 生成路径白名单）
- 验收：求值器 100% 行覆盖；BLOCKER 项放宽口径无法 activate；冲突口径导致 needs_human

### T14 确定性编排与意见书 · M
- 依赖：T08–T13
- 写：`pipeline/orchestrator.py`、`report/render.py`、`report/templates/report.md.j2`
- 验收：`python -m loanreview.pipeline --case dev-002` 输出意见书；结论来自 `derive_verdict`

### T15 评测执行器与基线 · M
- 依赖：T14
- 读：07 数据与评测 7.3–7.4
- 写：`evals/runner.py`、`evals/metrics.py`、`evals/baseline.json`
- 验收：`make eval SPLIT=dev MODE=pipeline` 生成报告；BLOCKER 误放行 = 0；把报告摘要贴进 PR

---

## 第 3 周：MCP 与蜂群

### T16 MCP 服务 · L
- 依赖：T15
- 读：05 工具全文
- 写：`mcp_server/server.py`、`mcp_server/guards.py`、`mcp_server/__main__.py`、`tests/integration/test_mcp_tools.py`
- 验收：05 章 5.4 的 6 个测试通过；在 Claude Code 中接入该 MCP 能手动完成一笔案件的 `rules_run` 与 `report_draft`

### T-S01 蜂群冒烟测试 · M（**高风险，先做**）
- 依赖：T16
- 读：04 蜂群 4.3、4.5
- 写：`scratch/swarm_smoke.py`（只跑 dev-002 一笔）、把结论写回 `docs/04-swarm.md` 4.5 节
- 验收：回答 4.5 节三个问题；主审成功创建 4 个任务并全部完成；成员工具清单无 shell / 文件写入
- 若失败：记录现象，蜂群模式用最小可行方式（leader + 1 成员）先跑通，其余按顺序加

### T17 蜂群运行器 · M
- 依赖：T-S01
- 写：`swarm/runner.py`、`swarm/events.py`（`to_ui_event`）、`swarm/skills_install.py`、`swarm/budget.py`
- 验收：dev-002 蜂群模式端到端完成；超预算或 MCP 不可用时自动降级 pipeline 且事件流有 `run` 降级事件

### T18 提示词与 Skill 完整化 · M
- 依赖：T17
- 写：`skills/lr-*/SKILL.md`（5 个）、`skills/loan-disbursement-review/roles/*.md`（补齐 5 个角色，参照 `payment_reviewer.md`）、`examples/`
- 验收：Swarm Skill 目录结构符合 04 章 4.7；运行一笔后成员说明文字符合 Skill 中的格式

### T19 蜂群评测 · S
- 依赖：T18
- 验收：`make eval SPLIT=dev MODE=swarm`；BLOCKER 误放行 = 0；生成蜂群 vs 基线差异表

---

## 第 4 周：工作台、人机协同、演进

### T20 后端 API · M
- 依赖：T17 ｜ 读：08 工作台 8.3–8.4
- 写：`api/app.py`、`api/routes_*.py`、`api/sse.py`
- 验收：OpenAPI 可访问；SSE 能收到 pipeline 与 swarm 两种模式的事件

### T21 前端工作台 · L
- 依赖：T20 ｜ 读：08 工作台 8.1、8.2、8.5
- 写：`web/`
- 验收：完成 08 章 8.6 演示脚本第 2 步的全部交互；证据点击跳页高亮准确

### T22 人机协同闭环 · M
- 依赖：T21
- 写：`api/routes_decisions.py`、`swarm/runner.py::human_reply`
- 验收：蜂群模式下，主审升级 → 工作台裁决 → 主审收到“裁决完成” → 意见书定稿，全程无需刷新页面

### T23 口径提案与演进集 · M
- 依赖：T22、T13
- 写：`policy/proposer.py`、`api/routes_policies.py`（含 dry-run）、前端口径库页
- 验收：按 06 章 6.3 顺序跑 E1–E6：待人工项数递减；E5 不误命中；口径命中写入 `policy_hit`

### T-S04 Skill 自演进验证 · S
- 依赖：T23
- 验收：确认 SDK 侧开关与 `evolutions.json` 产生方式，结论写回 06 章 6.2；工作台方法库页能展示待批准经验

---

## 第 5 周：加固与最终评测

### T24 最终评测（test 集只跑一次）· S
- 依赖：全部功能任务
- 验收：`make eval SPLIT=test MODE=pipeline` 与 `MODE=swarm` 各一次（带 `--i-know-this-is-final`），报告入库

### T25 加固 · M
- 写：错误处理、超时、重试、日志、Langfuse（可选）、`make demo`（一键起 MCP + API + Web 并载入样例）
- 验收：断网 / 模型报错时 UI 有明确提示；`make demo` 在全新环境 10 分钟内跑起来
- 12/19 冻结功能，之后只修缺陷

---

## 第 6 周：交付物

### T26 演示视频 · S
- 按 08 章 8.6 脚本录制，≤ 3 分钟；画面中不出现密钥、真实名称

### T27 答辩 PPT 与技术报告 · M
- 技术报告结构：问题与场景 → 架构（01 图）→ 蜂群设计（04）→ 护栏（05）→ 演进（06）→ 评测（07 指标 + test 结果）→ 生态使用清单（09.5）→ 数据合规（09.3）→ 既有项目申报（09.2）

### T28 开源准备 · S
- `THIRD_PARTY.md`、代码行数统计、README 七节、LICENSE、`.env.example`；按 09 章 9.1 自查表逐项勾选

### T29 打包提交 · S
- zip（≤ 500MB，若官方允许更大以官方为准）：可运行 DEMO 说明、视频、答辩 PPT、技术报告；命名按官方要求；提前两天提交
