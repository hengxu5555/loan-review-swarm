# 50 编排 · 任务

> 2026-11-03：实现、离线验证和外部验收的最新分项状态见 [本地交付说明](../../docs/17-local-delivery.md)。下列任务包含真实模型、原生宿主或质量门槛时，保留未勾选；代码存在或单元测试通过不等于整项验收完成。

> ORC-T1 是全项目第一个任务：先确认运行时行为，再按结果定稿 design.md 中标【待测】的部分。

- [ ] **ORC-T1 运行时冒烟（第 0 周，1–2 天）**
  - 文件：`spikes/README.md`（逐项记录 S1–S9 的结论、截图路径、框架版本）、`spikes/echo_mcp.py`（3 个假工具：`echo`、`needs_ok`（ask）、`whoami` 返回调用方传入的 actor）、`spikes/sdk_stream_probe.py`（打印 SDK 流中每个块的类型、成员、时间戳）
  - 步骤：
    1. WorkSwarm：安装一个只含 2 个角色的迷你团队 Skill + `echo_mcp.py`；测 S1–S5
    2. SDK：用 `build_team_spec` 的同款装配建 2 人团队，接 `echo_mcp.py`；测 S6、S7、S9
    3. SwarmFlow：`run_workflow(flows/loan_review.py)` 接真实后端跑一步；测 S8
  - 验收：S1–S9 每项有“成立 / 不成立 + 已采用的退路”；design.md 中对应【待测】改为【已核】或改写方案
  - 需求：ORC-R3.3、ORC-R4.1–4.2

- [x] **ORC-T2 角色卡加载**（即 AGT-T1）
  - 文件：`src/loanreview/harness/roles.py`
  - 测试：`tests/integration/test_team_spec.py::test_role_cards_complete`（已通过）

- [x] **ORC-T3 团队定义**
  - 文件：`src/loanreview/harness/settings.py`、`src/loanreview/harness/team_spec.py`
  - 测试：`tests/integration/test_team_spec.py`（3 项已通过：角色完整、ask 工具只在主审、`spec.build()` 成功且每个成员端点/轨道正确）
  - 后续：S7 不成立时增加 `build_prompt(card, inline_skill=True)` 并补测试
  - 需求：ORC-R4.1–4.2、SYS-R4

- [ ] **ORC-T4 任务图一致性**
  - 文件：`tests/unit/test_task_graph.py`
  - 内容：解析 `skills/lr-chief/SKILL.md` 第 1 节 JSON；断言 6 个任务、依赖与 design.md §2 表一致；范围中的检查项并集 = `checks.md` 的 20 项且两两不交；每项 owner 与 assignee 一致
  - 需求：ORC-R1.1–1.2、ORC-R2.1

- [x] **ORC-T5 MCP 子进程管理**
  - 文件：`src/loanreview/harness/mcp_proc.py`
  - 测试：`tests/integration/test_mcp_proc.py`：起停 3 次无残留进程；6 个角色端点工具数与角色卡一致；端口占用时自动换端口；`case_state()` 以只读方式打开
  - 本地证据（2026-10-23）：该文件 3 项集成测试通过（4.75 秒）；真实 localhost HTTP/MCP、临时案件凭据和隔离 SQLite，未调用模型。健康响应 PID 必须匹配本次子进程；8765 占用时保留原监听者，只清理本次 PID；只读快照使用 `mode=ro` 且缺库不创建。启动超时亦已验证子进程回收。
  - 依赖：TL-T15（角色端点）
  - 需求：ORC-R4.1、ORC-R5.3

- [ ] **ORC-T6 模拟审核员**
  - 文件：`src/loanreview/harness/officer.py`
  - 测试：`tests/unit/test_officer.py`：用 protocol.md 中的 P5 示例解析出项；按标注生成答复（含“沉淀为口径”）；匹配不到时的答复与计数；`approve()` 对一致/不一致的 decision_record 分别批准/拒绝；相同输入两次输出相同
  - 需求：ORC-R3.5、ORC-R5.4

- [ ] **ORC-T7 运行器与轨迹**
  - 文件：`src/loanreview/harness/runner.py`、`src/loanreview/harness/trajectory.py`、`src/loanreview/harness/budget.py`、`src/loanreview/harness/cli.py`（`python -m loanreview.harness.cli run --case <dir>`）
  - 测试：`tests/integration/test_runner_fake.py`：用假的 leader（脚本化产出块：文本、`__interaction__`、结束）驱动 `run_case` 的循环，覆盖审批、用户回合、预算中止、超时、stalled
  - 验证：`make run CASE=data/dev/dev-001` 真实跑 1 笔，产出 `runs/<ts>/dev-001/{trajectory.jsonl, mcp.log, result.json}`
  - 依赖：ORC-T1（S6、S9 结论）、ORC-T5、ORC-T6
  - 需求：ORC-R5.1–5.3

- [ ] **ORC-T8 单智能体运行**
  - 文件：`src/loanreview/harness/seed.py`、`src/loanreview/harness/single.py`
  - 验证：`make eval-agent AGENT=payment_reviewer CASE=data/dev/dev-003`
  - 需求：AGT-R1–R5 的单角色评测前提

- [ ] **ORC-T9 WorkSwarm 配置与安装**
  - 文件：`deploy/workswarm/config.snippet.yaml`（按 S1–S4 结论定稿）、`scripts/install_skills.py`、`scripts/install_mcp.py`（替换片段中的 `<仓库>` 为绝对路径并打印粘贴位置）、Makefile 目标 `install-skills`、`install-mcp`
  - 验证：干净的 WorkSwarm 中按 README 步骤安装后，团队模式说“请使用 loan-disbursement-review 技能审核 <dev 案件>”，能走到 P5
  - 需求：SYS-R1、ORC-R3

- [ ] **ORC-T10 方案对比（条件触发）**
  - 文件：`flows/loan_review.py`（已有，MockBackend 已跑通）、`scripts/flow_smoke.py`（已有）、`evals/compare_orchestration.py`
  - 触发：ORC-R1.3 或 ORC-R2.3 不达标
  - 验证：dev 集上 A/B 两列报告：结论准确率、待人工项召回、令牌、耗时
  - 需求：ORC-R6
