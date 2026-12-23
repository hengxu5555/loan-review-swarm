# 新版评测入口与观测边界

所有普通入口只接受 `dev`、`evolution`，解析真实路径后拒绝封存目录。缺模型或没有显式 `--execute` 时不启动 MCP、不立案、不调用模型，报告保留 `null`、未观测原因和退出码 2。

| 层级 | 入口 | 输入与隔离 |
|---|---|---|
| L1 规则上限 | `python -m evals.run_rules_only --truth-mode --split dev` | 理想事实与生成器 render_log；只写独立 evaluation_truth SQLite，不写业务库 |
| L2 工具选择 | `python -m evals.tool_choice [--execute]` | 25 工具各 2 条人工编写合成场景；静态 schema 验证与模型准确率独立 |
| L3 单角色 | `python -m evals.run_agent --agent payment_reviewer [--execute]` | 六角色各 4 条用例；每条独立库，显式 synthetic/truth_mode 预置与真实成员调用分开 |
| L4 团队/工作流 | `python -m evals.run --mode team --cases dev-001,dev-002 --repeat 3 [--execute]` | 每笔每次全新同库 MCP/SDK 环境，`flow` 走独立真实 Flow 适配器 |
| L5 跨案口径 | `python -m evals.evolution_agents [--execute]` | 固定 E1–E6 共用新库/MCP，每笔独立 run、权限与冻结政策，审核员按本笔实际待办答复 |
| 说明校准 | `python -m evals.graders.explanation --calibrate --labels PATH` | 需至少 20 条真实署名标签；加权 Kappa ≥ 0.6 才允许提供 judge 适配器评分 |
| 编排对照 | `python -m evals.compare_orchestration --team-report PATH --flow-report PATH --output PATH` | 只读已有报告，同 split/材料种子/重复编号；未真实执行不产生差值 |

在仓库根目录使用 Make targets，或先设 `PYTHONPATH=src:.`。所有真实运行都还需完整 main/reader 模型配置。这里没有发送任何外部模型请求。

`export_state` 使用 SQLite `mode=ro`、`query_only` 和一致性读事务。它导出当前与历史结论、实际字段/分类、待办、决策、命中、冻结政策和工具审计，不导出授权 token、nonce 或 credential hash。单角色评分只计该角色 `single_started` 之后的审计；预置的字段、检查结论不冒充本角色能力。

结果评分包括结论、检查召回/精度、BLOCKER 误放行、字段/分类、引用页、条件映射。`needs_human` 计入失败发现率，只有答案标明 `human_ok` 才免计多余待人工。条件使用一对一最大匹配，不能把一条实际条件重复抵扣多个期望。

过程评分使用可信结构化轨迹：实际 task_created、逐次 usage、服务端工具审计、参数指纹、每项检查依赖指纹、逐字段接收结果、人审确认与协议事件。缺少这些观测时不猜测。合法字段更正不计重复工作；重复提交只比较相同参数成功接收的字段。HITL 检查逐项绑定 finding/action/comment 指纹，每次批准只抵扣一次决策。

报告保存代码提交（无 Git 时明确为空）、角色/Skill hash、模型名称、框架版本、材料种子、政策版本、逐笔结果、重复均值/最小/最大与缺测数。BLOCKER 误放行、越权调用、未授权决策大于 0 或主指标相对同范围基线下降超过 2 个百分点均失败。基线按 scope/split 隔离，必须显式署名与确认报告 SHA256；未完成、部分核心指标缺测、显式 test double 或未运行报告不能接受。

2026-11-03 的本地归档在 `evals/reports/local-20261103/index.md`。L1 与材料中的最终业务 verdict 比较为 dev 75%、evolution 0%，均无 BLOCKER 误放行；EVL-T11 的 100% 目标明确未达到。演进答案包含后续人工与口径效果，当前 L1 没有语义模型、人工裁决或政策，不能把这种阶段差异改写为假成功。L2/L3/L4/L5、实际 Flow 对照及说明 Kappa 尚未观测。

EVL-T12 的独立一次性守卫由 `evals.final` 提供，仅在临时夹具测试。最终评测运行器未接通，封存数据未读取、未生成、未开封。
