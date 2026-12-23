# 模型选型与真实评测准备

2026-12-22 已对单个百炼工作空间做小范围联调。详见[实测结果与失败边界](delivery/real-model-20261222.md)。以下记录保留 12 月 9 日的评测协议与当时状态。

截至 2026-12-09，尚无本轮真实模型调用或选型结果。以下是可执行评测协议和本地接口验证，不是候选模型质量排名。示例配置中的 `candidate_a`、`candidate_b`、`OWNER_SET_*` 和 `provider.invalid` 都是占位符；尚未选定供应商、具体模型或付费限额。

## 统一入口

交付包先执行 `uv sync --frozen` 创建 `.venv`；锁定 openJiuwen 0.1.22。本轮实际验证另用隔离的 `var/upgrade-20261207/.venv`，未更新共享环境。公开候选配置：`evals/configs/semifinal.example.json`。每个候选声明 main、reader、judge、vlm 四个别名的模型名、接口地址、温度以及**密钥环境变量名**，禁止填 `api_key` 原文。负责人在自己的终端设置相应环境变量；该入口不加载 `.env`。

默认计划模式只核对公开材料和代码摘要，不解析密钥、不立案、不启动 SDK、不调用模型；预期退出码为 2，含义是未运行。

```bash
PYTHONPATH=src:. .venv/bin/python -m evals.campaign \
  --config evals/configs/semifinal.example.json \
  --out-dir var/evaluation-20261209
```

负责人替换公开候选元数据后重新生成计划，核对 `plan.json` 的案件数、重复次数、每案预算、名义 token 总额和 `plan_sha256`。实际执行要同时传入 `--execute --approve-plan-sha256 <已审阅指纹>`。材料、代码、配置或任务变动都会使旧授权失效。每个任务前再次检查摘要；所有候选先完成密钥配置校验，再开始第一个模型请求。指纹授权也可直接由明确给出的 CLI 参数完成，不需要第二个应用审批流程。

```bash
PYTHONPATH=src:. .venv/bin/python -m evals.campaign \
  --config <仅含公开模型元数据的配置.json> --profiles matrix \
  --out-dir var/evaluation-real --execute --approve-plan-sha256 <该计划指纹>
```

本轮没有执行上述实际调用命令。默认 600,000 token/案与 900 秒/案沿用现有运行保护上限，**不是选型实验测出的推荐限额**。应先用 `roles`、`matrix` 小范围运行，按实测重新确定预算；不建议直接执行全部 profile。报告保留在途响应导致的超限，不以停止后续调用等同于严格预付费限额。

## 运行矩阵

| profile | 实际执行入口与固定范围 | 解释边界 |
|---|---|---|
| `roles` | 六角色各自 `evals.run_agent`，每角色现有 4 个用例 | 除录入员外可使用显式理想前置；不计为全案抽取能力 |
| `matrix` | dev-001、dev-002 × 2–3 个候选 × 2 次，`evals.run` Team | 相同材料、角色卡、Skill、预算；四模型别名均记录 |
| `dev20` | 全部 20 个 dev，一案一隔离库 | 不读取封存集，不把脚本结果充当模型结果 |
| `team-flow` | 同两案 × 2 次 × Team/Flow | Flow 无 verifier/challenger，差别显式列出 |
| `evolution` | `evals.evolution_agents`，E1→E6 同库顺序，每案独立 run/token | 实际政策版本冻结；模拟审核员必须逐项匹配当前发现 |
| `scans` | `evals.scans`，公开 dev/evolution 共 57 个唯一扫描页 | 只转写，不造字段或审核结论；原始 PDF SHA 校验 |
| `ablation` | Team 与 single-context（双方reader统一main）；Flow cap=1/3；独立库 E1→E6 口径授权开/关 | 三组对照分别记录；单上下文用一个Agent，Flow各节点仍独立上下文 |
| `repeats` | dev-001、dev-002 各连续 3 次 | 只有真实持久定稿、逐次结论正确、无越权/误放、预算内才通过 |

全部 profile 的计划含 20 个批次；总案次和 token 名义额度以当次计划为准。演示案件当前按方案固定为 dev-001/dev-002；若负责人改选演示案件，应显式修改协议并生成新计划。

`evals.run --mode single-context` 接 `harness.single_context.run_single_context`：同一 DeepAgent、固定会话 ID 和连续 SDK ContextEngine 历史；固定 Flow 程序只调度阶段，不创建多个 Agent。0.1.22 每次 stream 关闭队列，因此每轮创建新的 Session 流包装，保留同一会话 ID 与历史，而非复用 Python Session 对象。每阶段只签一个角色令牌、移除旧工具；服务端在同案进程锁内再次校验，旧排队请求不能跨阶段继续执行。裁决仍用实际 ConfirmInterruptRail、精确参数/快照绑定的一次性确认。所有阶段共用原 SQLite 预算账本；失败不降级为脚本成功。

该对照只有业务角色，未执行团队 verifier/challenger，报告明确 `shared_model_context=true`、`verifier_executed=false`。双侧将 reader 映射到同一个 main 模型以减少模型差异；固定顺序与并行/复核机制仍是显式实验差异。Flow cap=1 的独立上下文对照单列。

关闭口径的对照只更改模拟审核员的 `promote_to_policy=false`，并拒绝 `policy_activate`；不改变原材料、检查规则、人工裁决动作或答案。开启口径仍要求真实决策来源、干跑、一次性确认，E5 的陷阱不放宽。

## 指标、预检与校验

候选结果保存模型/接口摘要/温度、四别名、SDK 版本、角色和 Skill 指纹、数据种子、政策版本、token/耗时和真实轨迹。逐笔结果先于汇总；部分缺测不能靠均值伪装全量成功。

选型报告对应六项指标：工具调用成功率（明确是服务端成功调用占比，不等同语义正确）、字段受理率、结论一致率、BLOCKER 误放行、token 与耗时。BLOCKER 误放行、越权调用、未经授权裁决必须为 0。`awaiting_human` 草稿可以用于过程诊断，但不计三次完整演示成功。

`validate_report` 检查授权案件与重复编号、模型来源、正且可信的用量、耗时/预算、持久导出的 case/run/用量对应、轨迹文件、硬门槛及重复演示定稿。可只读校验已有报告：

```bash
PYTHONPATH=src:. .venv/bin/python -m evals.campaign \
  --config <公开配置.json> --profiles matrix \
  --validate-report <实际report.json> --job-id <计划中的任务ID>
```

任务图错误率只有逐案完整观测时计算。`review_loop_rate` 统计实际 task_review_vote 中“失败票达到创建时轮次上限或实际轮次超限”的任务占比：分母是同时观察到有效轮次与 task_created 上限的任务，重复投票不增加轮次数。缺事件/上限保持 null；输出轮次数和标记任务 ID，5% 为比较阈值。该指标是复核循环风险代理，不能据此声称一般超时就是死锁；因果死锁率仍 null。Team/Flow 10%/5% 切换阈值尚未取得可比较的真实观测，当前没有据此选定演示模式。

57 页转写报告记录成功、未知、原文行召回和真实用量。`render_log` 只在转写结束后供评分使用；不会进入 VLM 提示词。转写成功不代表字段受理或视觉签章通过。扫描字段受理率由真实 Team/Flow/录入员运行中的 `field_submissions` 审计单独统计，按引用页定位扫描来源；混合 PDF 中无法定位来源的提交另计未知。没有提交时指标为 `null`，不填 0。

## FIN-T13 的可行迁移

固定 openJiuwen 0.1.22 提供 `TaskCompletionRail(max_rounds, timeout_seconds, evaluators)`；SDK 实现位于 `openjiuwen/harness/rails/task_completion_rail.py` 与 `harness/schema/stop_condition.py`。它只控制 `enable_task_loop=True` 的外层循环，不能替代正在执行中的模型/工具超时或内部 ReAct 轮数限制。

`harness/completion.py` 继承真实 `TaskCompletionRail`，复用 SDK `MaxRoundsEvaluator` / `TimeoutEvaluator`，并在首位增加读取共享 `BudgetCheckpoint` 的停止条件。命中限制同时标记原 `RunControl` 失败。SDK 本地 `TokenBudgetEvaluator` 只见当前循环用量，故不替代六角色、judge、VLM 的持久总账。重试/resume 不重置账本。

六个团队成员和临时复核者挂载该轨道；不装 goal manager、completion promise 或额外评估模型。RoleGuard 的请求前权限/预算闸门、内部 `max_iterations`、900 秒宿主超时、一次性确认继续有效。Single/Flow 采用一次有界 ReAct 调用，明确移除不生效的外层轨道，保留原宿主保护。

本地验证包括真实 SDK spec 构建/轨道挂载、轮数/超时/缺用量/服务端失败、跨成员与工具共用 SQLite 账本，以及真实 Flow engine 的串行/并行配置。测试中的模型为显式替身，不代表已完成真实模型稳定性验收。

## 当前缺少的实测事实

- 尚未选定任何真实候选模型；工具选择、抽取、结论一致率、耗时与成本均未测。
- 两案各三次、dev20、Team/Flow、E1→E6、扫描57页和消融均有入口，真实结果尚未生成。
- 20/20、6/6 脚本人审结果和历史本地测试数量，不用于代替本轮真实模型指标；E6 初始人工待办仍不能宣称为零。
- WorkSwarm/JiuwenSwarm 原生宿主在本轮检查的位置未检测到；SDK 导入/构建不等同原生宿主确认桥或端到端验收。

E1→E6 的 `initial_manual_counts` 只在审核员实际首次观察到裁决前草稿时冻结 all/semantic。未观察到初始草稿保留 null；累计 `human_queue` 不倒推初始待办。
