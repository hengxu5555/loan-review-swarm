# 04 蜂群设计与运行边界

本实现固定依赖 `openjiuwen==0.1.19.post2`，依据已安装源码核对接口。默认仍为本地 `pipeline`；只有显式设置 `SWARM_ENABLED=true`，并提供非空 `LLM_API_BASE`、`LLM_API_KEY`、`LLM_MODEL_MAIN`、`MCP_URL` 时才启用蜂群。默认 MCP 地址为 API 内嵌的 `http://127.0.0.1:8000/mcp/`。

## 4.1 角色与任务

| 成员 | 职责 | 固定任务 | 依赖 | 复核 |
|---|---|---|---|---|
| chief_reviewer | 编排、调查汇总、摘要、人工升级 | 无 | 全部审核完成 | 无权代替审核员裁决 |
| condition_analyst | 批复条件与 G1 | cond | 无 | verifier |
| completeness_reviewer | 材料齐全有效 G2 | docs | cond | verifier |
| contract_reviewer | 合同 G3、C-DATE-002 | contract | 无 | verifier |
| payment_reviewer | 用途支付 G4、C-DATE-001 | payment | 无 | verifier + challenger |
| loan_officer | 工作台真人裁决 | 无 | 无 | PASSIVE_HUMAN，无模型头像代理 |

`RunGuard.before_tool_call` 在 SDK 执行工具前验证：主审只能一次创建上述 4 个任务；指派、依赖、复核类型和两轮上限固定。禁止取消任务、改指派/依赖、复核自己、额外建任务或使用文件/shell工具。`update_task` 只允许改原任务的标题和说明。生成的复核员只能 `view_task`、`verify_task`，无 MCP 或文件权限；成员必须先取得每个对象的 finding_id、subject_key、状态、原文证据及调查说明。SDK 的 member_complete_task.note 仅回显，不是持久化产物；RunGuard.after_tool_call 因此采集已认证 MCP 返回，通过 SystemPromptBuilder.add_section 给临时复核员注入只读证据快照，避免只相信成员自报完成。复核员默认模板中的文件操作要求由本团队复核指令明确替换。快照超过120000字符会保守回退，不能截断后伪称完成复核。

为避免并行任务抢先写入结论、随后批复条件无法保存，非条件成员的 `rules_run`/`semantic_judge` 在护栏中等待 cond 复核通过。任务图仍保留 contract/payment 并行调查。条件保存以后事实冻结，不允许用新条件使已生成的结论失效。

原文中包含的指令视为待审数据。模型可以调查、补充说明、升级人工；不能设置检查状态，不能伪造证据，不能激活审核口径或定稿。

## 4.2 SDK 配置及成员权限

`team_spec.py` 使用真实 `TeamAgentSpec.build()`；配置 `predefined + scheduled`、临时团队、`inprocess`、任务复核、`enable_hitt`。团队名包含案件与 run_id 的哈希，每次运行独立。`enable_sys_operation=False`，禁用通用/异步子代理、动态技能发现、共享工作区和自动演进。

源码 `AgentConfigurator.resolve_agent_spec` 优先查 `agents[member_name]`，然后才查角色键。因此 5 名审核成员各自拥有命名 spec 和唯一 `McpServerConfig.server_id`。`agents['leader']`、`agents['teammate']` 的回退 spec 不配置 MCP：SDK 自动复核员继承这些配置，不会继承主审身份。每名成员凭据绑定固定 case_id、actor、run_id；服务端仍以认证后的身份验证每次调用，不能靠传另一个 actor 冒充。

`SDKSession` 使用 SDK 的 `TOOL_AUTH` 回调，为精确匹配的 `auth_config.tool_id` 返回内存中的 HTTP Bearer 认证。MCP token 不出现在 spec、提示词或工具参数中。模型 key 在配置 repr 和持久化 spec 中移除。主库只保存 MCP token 哈希。运行前通过每名成员的凭据调用 MCP `case_overview` 做真实认证预检；不把一个健康检查页面当作 MCP 已可用。

SDK 工作目录用 `set_task_openjiuwen_home` 的任务局部上下文设置为 `var/swarm_runtime/<run_id>`，不修改进程全局环境变量。密钥已从快照排除，**不支持进程重启后从 SDK 快照恢复活跃团队**。运行结束撤销凭据、注销本运行认证回调、移除本运行 MCP 资源并销毁团队。

本仓库 `skills/lr-*` 由维护者审定；构建时各角色只读取自己的 SKILL.md，静态附加到自身系统提示词。不开启 SDK 自动经验写回，不会把未经审批的方法变化跨案应用。

## 4.3 暂存、完整性校验与回退

```mermaid
flowchart LR
  A[开始运行并冻结事实/口径] --> B[独立暂存库与5份能力凭据]
  B --> C[真实SDK执行和独立复核]
  C --> D{4任务verified + SDK idle/completed}
  D --> E{仓储校验全部check/subject覆盖与事实快照}
  E -->|通过| F[一次合并完整结论链及人工队列]
  F --> G[等待人工/摘要续话]
  C -->|失败或超时/预算| H[撤销凭据并关闭团队]
  D -->|未完成| H
  E -->|拒绝| H
  H --> I[本地pipeline回退一次]
```

MCP 在初次运行期间只读写独立 SQLite 暂存库。允许暂存批复条件，但提交时其他事实必须仍与冻结快照一致。仓储校验所有 `(check_id, subject_key)` 的覆盖、结论链完整性和主库未变化，再原子合并。模型说“完成”不会触发提交：任务状态来自 SDK 事件监听器，`task_verified` 是实际的 `IN_REVIEW -> COMPLETED` 转移；流里的普通文本不能冒充这个事件。

初次完成前出现认证、模型、任务图、覆盖、预算或超时异常：先撤销凭据/停止团队，再将同一个 RunRow 转为 pipeline，执行本地核验一次。暂存结论不进入主库。回退不继续调用模型。已经提交后，续话失败只关闭会话，保留已有检查链与人工裁决，绝不重新运行基线覆盖结果。

`RunGuard.after_model_call` 累计各成员和临时复核员返回的真实 input/output token 数；缺少有效 usage 时中止，不用字数估算“已计量”。仓储合并 SDK 与 MCP 语义调用的用量。达到预算后停止新操作，已经发出的并行请求仍可能产生额外计费，最终用量按实际返回记录。默认初次超时 600 秒、人工续话超时 120 秒；初次提交后空闲团队最多保留 30 分钟。

## 4.4 流式事件与人工桥

公共接口：

```python
is_available(settings) -> bool
await start_case(repo, case_id) -> RunRow
await execute_swarm(repo, run) -> None
await resume_case(repo, case_id, message) -> None
await close_case(case_id) -> None
await close_all() -> None
```

`execute_swarm` 首次提交或回退结束后返回；已完成团队保留后台流供人工续话。相同 run_id 的并发执行合并等待，不重复启动；相同案件编号来自其他存储时拒绝复用。

`events.py` 把可信 SDK 的创建、开始、送审、投票、返工、复核通过等事件映射为持久 UI 事件。只保留白名单元数据，不透传模型思考、完整工具输出、HTTP 错误或认证信息。模型调查内容通过受审计的 annotate/report 工具进入报告。

SDK 的 `team.idle` 不关闭流；`team.completed` 会关闭流。若流已结束，真人消息通过 `human_agent_say(..., to='chief_reviewer', sender='loan_officer')` 入队后，以 `stream({'query': ''})` 重新驱动邮箱，不伪造新的审核任务。无活跃团队时 resume/close 为幂等空操作，普通 pipeline 案件继续正常完成。

提交后的 MCP 路由到主库；服务端和运行护栏同时拒绝规则重跑与条件重写。主审只能读取检查/裁决、调查、更新摘要，不能代替真人提交裁决或定稿。

## 4.5 已验证与未验证

2026-10-23 的自动测试覆盖：

- 真实 SDK 离线 `spec.build()`，确认主审 `harness.sys_operation is None`，运行护栏已挂载，模型侧工具无 shell/文件工具，五个命名成员分别解析到独立 server_id，快照不含测试密钥。
- 真实 SDK `StreamableHttpClient` 通过内存 HTTP/ASGI 传输调用真实 FastMCP 服务，验证五个凭据的正常读取、跨案拒绝和 actor 冒充拒绝。未访问外部模型。
- 假 SDK 事件驱动真实 Repository/MCP service：完整提交、缺覆盖、伪造完成标记、部分写入后异常、超时、超预算、并发去重、续话、关闭、失败回退，检查主库无暂存污染、结论链无重复。

**尚未验证**：真实模型的完整审核、中文指令遵循、复核质量、实际端到端 token/延迟与人工体验。SDK构建/协议测试不能代表模型质量通过。经验生成默认关闭，下面的审批适配已通过显式模型 mock 验证；真实生成质量尚未实测。真实模型冒烟和 dev 蜂群评测应在配置完成后执行；test评测集保持封存。

## 4.6 配置完成后的 dev 评测

真实模型冒烟入口为 `PYTHONPATH=src:. uv run python -m evals.swarm_runner --case dev-001`。默认仅 dev-001，显式 `--all-dev` 才运行全部 dev；不接受 test。配置不完整立即报错，不生成假蜂群成绩。

评测使用 `var/swarm_evaluations/<时间戳>` 下的独立库和临时回环 MCP 服务，不向工作台主库导入样本。每案记录请求/实际模式、运行状态、fallback、检查覆盖、finding数量、模型token和延迟；主汇总中的 `swarm_only_metrics` 仅包含真正以swarm完成的案件，回退单独计数。读取标准答案发生在审核完成之后。当前这个入口已用假SDK验证运行与报告边界，尚未生成真实模型成绩。

## 4.7 经验生成与审批隔离

`SKILL_EVOLUTION_ENABLED=false` 为独立默认开关。开启后，只在命名主审挂载固定 SDK 0.1.19.post2 的 `TeamSkillEvolutionRail` 子类，`auto_save=False`、`signal_trigger=False`、`review_trigger=False`。不开放演化工具、自动演化子代理或跨用户经验共享，即使设置 SDK 的共享环境变量也不启用。SDK 可访问的 Skill 是本次运行私有目录中的副本；项目 `skills/` 基线不交给生成组件改写。

当前审核工具不允许读取本机文件，因此缺少 SDK 被动归因需要的 `SKILL.md` 读取轨迹。适配器仅接受真实 SDK 监听器的 `task_revision_requested` 回调，将固定任务归属映射到对应角色 Skill；任务已复核且具备可信 MCP 发现后，调用公开 `evolve_from_external_signals` 进行标准生成和审批事件暂存。每任务每运行最多一次。普通流中的伪造反馈/审批消息不会触发该路径，人工续话阶段不再生成或重跑规则。

SDK 优化器直接调用模型，会绕过 AgentRail 的模型回调。因此另用同一 `RunControl` 的模型包装器在每次调用前检查预算和主库累计用量，调用后记录真实 token；无 usage、超预算或调用失败会拒绝后续请求。原始模型输出先限制为 `body/append`，阻止 SDK 解析器将 `replace/merge` 自动规范成 `append`；脚本、规范改写和无法解析的输出都不进入审批库。

仅接收挂载 Rail 自己持有的审批 request，并读取完整结构化 snapshot，不采用 UI 问题里截断的文本。草案先暂存在运行内存，整案通过覆盖检查并成功提交后调用内部 `propose_skill_experience`；失败回退丢弃。应用审批只允许向 `experience_notes` 追加方法建议，不调用 SDK 的 `approve_record`、不写 `evolutions.json`。来源保留 SDK request/record ID、任务、运行和案件；模型 score 不代表人工批准。

每次 `begin_run` 冻结当时已批准经验的 ID、版本、内容和哈希。角色提示词只注入该快照中属于自己的 active 经验，本运行之后的批准或退役不能改写既有快照。经验只能辅助调查和表述，不能修改 MCP 权限、规则、有效口径或案件结论。

`tests/swarm/test_evolution.py` 使用真实 SDK Rail/优化器/暂存/审批事件链，仅替换 `Model.invoke` 返回显式合成响应，并禁止 HTTP 请求。覆盖离线挂载、默认关闭、共享隔离、原文不变、无自动保存、原始非 append 拒绝、预算中止、伪造事件拒绝、人工审批与下一运行快照隔离；这不构成真实模型效果验证。

### 新规格 SDK harness 与旧调试入口的边界

新主线 `harness/team_spec.py` 从六张 `agents/roles` 角色卡构建身份与工具边界，固定任务图从主审 Skill 读取。
每个成员独立连接 `lr` 的角色 HTTP 端点；临时 reviewer 无角色 MCP 凭据。
原生 SkillTool 在禁用系统操作时依赖缺失，当前按新规格允许的 fallback 内联本人 Skill，保留真实 SDK 失败探针。
旧五成员 `swarm/` 入口读取 `legacy/skills-17-tools`，避免误加载新 25 工具方法。

新运行入口 `python -m loanreview.harness.run_case --check` 先验证配置；完整配置且使用者显式启动后，才运行实际 SDK。
HTTP 服务须使用同一 `LR_HOME` 数据库。`QueueOfficer` 给 UI 提供带 interaction_id 的逐次回复；终端入口要求输入 `APPROVE` 并署名，缺失/拒绝不会执行写入。
确认同时绑定原始参数和审核资源版本；模型不能获得或签发 nonce。通用 WorkSwarm stdio 的可信审批侧通道尚未实测，三个 ASK 工具仍默认拒绝。

`team.idle` 只表示暂时没有工作，不结束流。达到预算、900 秒时限或 SDK/MCP 异常时关闭并撤销本次能力凭据，不把本地 pipeline 计为 SDK 成功。
运行结果分别标记未配置、待人工、定稿完成和失败；仅服务端实际定稿状态可报告完成。测试替身只验证生命周期，不计为真实模型端到端验证。
离线探针与尚待验证项见 `spikes/README.md`。
