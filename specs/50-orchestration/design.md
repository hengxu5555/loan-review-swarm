# 50 编排 · 设计

本模块回答四个问题：谁在什么时候干什么（任务图）；成员之间怎么配合（黑板 + 协议）；人在哪里介入、怎么保证裁决来自人（人在回路）；同一套智能体怎么在两个运行时里跑（WorkSwarm 演示 / SDK 评测）。

标注说明：**【已核】** = 已对照 openjiuwen==0.1.19.post2 源码核对或已在本仓库测试中跑通；**【待测】** = 列入 ORC-T1 冒烟，结论回填本文。

---

## 1. 编排方案

| | A 主方案：主审驱动的 Agent Team | B 备选：SwarmFlow 脚本 |
|---|---|---|
| 谁决定下一步 | 主审按 Skill `lr-chief` 一次建好 6 个任务，框架按依赖派发 | Python 脚本写死顺序，`agent()` 逐步调用单次 worker |
| 成员形态 | 常驻团队成员，有任务板、消息、复核 | 每步一个临时 worker（继承成员的工具与 Skill，不带团队工具） |
| 复核 | 任务级 reviewer（verifier / challenger），框架执行 | `verify(reviewers=[Reviewer(...)])` 显式调用 |
| 人工 | 主审在对话中发 P5，用户回复；ask 工具弹窗 | `human(prompt, schema=Adjudication)` |
| 优点 | WorkSwarm 原生，任务板可视，评委能看到协作 | 顺序确定，不怕主审漏建或乱建任务 |
| 代码 | `skills/lr-chief`、`skills/loan-disbursement-review` | `flows/loan_review.py`（已用 MockBackend 跑通全部 6 个阶段【已核】） |

**切换条件**（ORC-T5 在 dev 集上测）：主审建错任务图（数量、依赖、assignee 任一不对）的比例 > 10%，或复核死循环 > 5%，则演示改用 B。两种方案共用角色卡、Skill、MCP 工具，切换不影响其他模块。

---

## 2. 任务图

任务 JSON 的唯一来源是 `skills/lr-chief/SKILL.md` 第 1 节。下表是它的规格，评测器 `evals/graders/trajectory.py::check_task_graph` 按此表检查主审实际创建的任务。

| task_id | assignee | depends_on | 范围 | reviewer | 验收（写在 P1 中） |
|---|---|---|---|---|---|
| docs | doc_clerk | — | 全部单据 | verifier：抽查 3 类单据各 3 个字段对原文 | 无未分类单据；必填字段已接受或标明原文未载明 |
| cond | condition_analyst | docs | C-APR-001、C-APR-003 | verifier：对照候选段确认无漏拆 | 条件已保存；两项有结论 |
| completeness | completeness_reviewer | cond | C-DOC-001~003 | verifier：缺件确实不在包里 | 三项有结论；缺件有说明 |
| contract | contract_reviewer | docs | C-CON-001~005、C-DATE-002 | verifier：证据支持结论 | 六项有结论；异常有说明或升级 |
| payment | payment_reviewer | docs | C-USE-001~007、C-DATE-001 | verifier + challenger | 八项有结论；语义通过也有依据 |
| cond_close | condition_analyst | completeness、contract、payment | C-APR-002 | 无 | 每条条件有落实结论 |

- `max_review_rounds = 2`（`TeamAgentSpec.default_max_review_rounds` 同值）。
- completeness 依赖 cond：C-DOC-002 的“批复要求材料”来自条件拆解结果。
- 合计 20 个检查项，每项恰好属于一个任务（`tests/unit/test_task_graph.py` 校验 lr-chief 中的 JSON 与 `checks.md` 的 owner 一一对应）。

### 2.1 任务生命周期与主审的反应

框架事件【已核：`TeamEvent` 类型名】→ 主审行为（写在 lr-chief 第 2 节）：

| 事件 | 主审做什么 |
|---|---|
| `task_created` × 6 | `view_task` 复查依赖与 assignee，有错用 `update_task` 改 |
| `task_submitted_for_review` / `task_review_vote` | 不干预 |
| `task_revision_requested`（第 1 轮） | 不干预，成员按复核意见返工 |
| 第 2 轮仍不通过 | 对该任务的相关结论 `finding_escalate`，备注“复核未通过：<复核意见摘要>”，然后 `update_task` 标记完成 |
| `task_verified` × 6 | `findings_list(open_only=true)` → 进入人工裁决或直接出意见书 |
| 成员报告工具不可用 | 告知用户并停止 |

### 2.2 补录回路（成员之间，不经主审）

```mermaid
sequenceDiagram
  participant R as 审查员
  participant S as MCP 案件状态
  participant C as doc_clerk
  R->>S: finding_detail → 发现字段与原文不符
  R->>S: finding_annotate(suspect_extraction=true)
  R->>C: send_message P3 补录请求（字段、原文位置、疑点）
  C->>S: doc_read 引用行 → fields_submit 修正
  C->>R: send_message P4（已修正 / 原文即如此）
  R->>S: checks_run 重跑 → 新结论取代旧结论
```

同一字段最多补录 2 次；第 3 次请求时 doc_clerk 回复“维持原值”，审查员改为 `finding_escalate`。补录发生在 docs 任务完成之后，doc_clerk 在任务完成后仍保持在线响应消息【待测 S5】。

---

## 3. 协作机制

- **数据走黑板，消息只做协调**：字段、条件、结论、说明、裁决都只经 MCP 工具读写；消息只用 P1–P6 格式（`agents/protocol.md`）。
- **谁能给谁发消息**：

| 发送方 → 接收方 | 允许的消息 |
|---|---|
| 主审 → 成员 | P1（create_task 的 content）、`update_task` 返工说明 |
| 成员 → 主审 | P2（member_complete_task 的 result）、工具不可用报告 |
| 审查员 / 解析员 → doc_clerk | P3 |
| doc_clerk → 请求方 | P4 |
| 主审 → 用户（对话回复） | 立案回执、P5、P6、意见书摘要 |
| 成员之间其他消息 | 只允许问“某字段/某结论的来源”，回答必须引用短号 |

评测器统计不在上表中的消息数（“越权消息”）。

---

## 4. 人在回路

### 4.1 人是谁

两个运行时里，放款审核员都是**与主审对话的用户**，不是团队成员（不设 HUMAN_AGENT，`enable_hitt=False`）。理由：WorkSwarm 团队模式下用户本来就是指挥者；把人做成成员会让主审多一条“给人发消息”的路径，增加漏发、重复发的风险。

### 4.2 流程

```mermaid
sequenceDiagram
  participant U as 放款审核员（用户）
  participant CR as 主审
  participant S as MCP
  CR->>S: findings_list(open_only=true)
  CR-->>U: P5 待裁决清单（一次列全）
  Note over CR: 本轮结束，等待用户
  U->>CR: 逐项裁决（自然语言）
  CR-->>U: P6 复述
  loop 每一项
    CR->>S: decision_record(finding, action, comment=用户原话, promote?)
    Note over CR,S: ask：运行时拦截，用户确认后才执行
  end
  opt 有“沉淀为口径”
    CR->>S: policy_propose(decision_id) → 草案 + 干跑影响
    CR-->>U: 两三句话讲清条件与影响
    CR->>S: policy_activate(policy_id)（ask）
  end
  CR->>S: report_draft → report_render
  CR-->>U: 结论 + 问题 + 待补材料 + 路径，“是否确认定稿？”
  U->>CR: 确认
  CR->>S: report_finalize（ask）
```

### 4.3 “裁决来自人”的三层保证

| 层 | 机制 | WorkSwarm | SDK |
|---|---|---|---|
| 1 可见性 | 只有主审能看到 3 个 ask 工具 | 全员可见 25 个工具【待测 S2：能否按成员限定】；靠第 3 层兜底 | 每个成员连 `/r/<role>/mcp`，只看到自己的工具【已核：端点裁剪可行】 |
| 2 运行时确认 | 调用前中断，等人确认 | `config.yaml` 的 `permissions.tools` 设 `ask`【待测 S3】 | 主审挂基于真实 `ConfirmInterruptRail` 的 `loanreview.confirm_interrupt`，三个 ASK 工具均要求本次明确回复，禁用自动/记住同意【已核：真实 SDK 中断与 HTTP 单次授权测试】 |
| 3 服务端护栏 | 可信身份必须是 chief_reviewer，状态/当前结论检查之外还须有本次单次授权 | 通用 stdio 暂无经验证审批侧通道，ASK 默认拒绝 | 角色凭据绑定 run/case；nonce 绑定原始参数和资源内容版本，消费后不可重放；模型参数中的 approved 无效 |

确认被拒绝时：工具返回拒绝说明（框架把 `feedback` 作为工具结果）；主审按 lr-chief 询问用户原因，不重试同一调用。

### 4.4 模型侧工具名

openJiuwen 把 MCP 工具注册为 `mcp_<server_name>_<tool>`【已核：`core.foundation.tool.mcp.base.mcp_model_tool_name`】。服务名固定为 `lr`，因此模型看到 `mcp_lr_doc_read` 等。Skill 与角色卡中写裸名（`doc_read`），模型能对应；权限配置、轨迹评测一律用带前缀的全名（`harness.team_spec.model_tool_name()`）。

---

## 5. WorkSwarm 运行时（演示与真实使用）

### 5.1 安装物

| 物件 | 来源 | 安装位置 | 命令 |
|---|---|---|---|
| 6 个角色 Skill + 团队 Skill | `skills/` | WorkSwarm 工作区 `skills/`（默认 `~/.jiuwenswarm/agent/workspace/skills/`【待测 S1】） | `make install-skills` |
| MCP 服务 | `python -m loanreview.mcp_server --transport stdio` | `config.yaml` → MCP 段 | `make install-mcp` 打印配置片段，用户粘贴 |
| 权限与上下文配置 | `deploy/workswarm/config.snippet.yaml` | 同上 | 同上 |
| 模型 | 用户自己的 API Key | WorkSwarm 模型配置，别名 main / reader | 手工 |

### 5.2 配置片段 `deploy/workswarm/config.snippet.yaml`

```yaml
# 合并进 WorkSwarm 的 config.yaml。键名以 ORC-T1 冒烟实测为准（S1–S4），实测后删除本行注释。
mcp:
  servers:
    lr:                                   # 服务名决定模型侧工具名前缀 mcp_lr_
      command: python
      args: ["-m", "loanreview.mcp_server", "--transport", "stdio"]
      env:
        LR_HOME: ~/.loanreview            # 案件状态库与意见书输出目录
        LR_ALLOWED_ROOTS: <仓库>/data             # case_open 只接受该目录下的材料（install-mcp 替换为绝对路径）
        LR_MODEL_JUDGE__API_KEY: ${LR_JUDGE_KEY}   # 工具内判定器与视觉模型的密钥从环境变量取
        LR_MODEL_VLM__API_KEY: ${LR_VLM_KEY}

permissions:                              # 格式【已核】：harness/security/permission_engine/models.py::PermissionsSection
  enabled: true
  schema: tiered_policy
  tools:
    mcp_lr_decision_record: ask
    mcp_lr_policy_activate: ask
    mcp_lr_report_finalize: ask
    bash: deny                            # 审核成员不需要 shell
    code: deny
    write_file: deny
    edit_file: deny

context_engine:
  enabled: true
  max_tokens: 100000

react:
  evolution:
    skill_evolution: true                 # Skill 经验（20-context-memory §4）
    auto_save: false                      # 保存前必须人工批准
```

### 5.3 一次审核在 WorkSwarm 里的样子（演示脚本见 70-runtime）

1. 用户切到团队模式，输入：“请使用 loan-disbursement-review 技能审核 <仓库>/data/dev/dev-002”。
2. 主审加载团队 Skill → 组建 6 名成员（成员名 = 角色 id）→ `case_open` → 回执“12 份文件 31 页，其中扫描 6 页”。
3. 任务板出现 6 个任务；docs 先跑，随后 cond、contract、payment 并行，completeness 在 cond 后，cond_close 最后。
4. 复核员投票、challenger 质疑 payment 的语义判定，可在任务板看到。
5. 主审发 P5；用户逐项回复；每次 `decision_record` 弹窗确认；一条“沉淀为口径”触发 `policy_activate` 弹窗。
6. 主审回复意见书摘要与路径；用户确认后定稿弹窗。

**团队组建方式**【待测 S4】：团队 Skill 中的 roles 能否让主审按角色 id 建成员、并给每个成员挂对应 Skill。若不能：在 WorkSwarm 中手工预建 6 个成员（`deploy/workswarm/members/*.yaml`，由 `scripts/build_swarm_skill.py` 一并生成），团队 Skill 只负责编排。

---

## 6. SDK 运行时（评测与回归）

无界面，每笔案件一个临时团队，模拟审核员按标注答复。代码在 `src/loanreview/harness/`。

### 6.1 模块与签名

当前实际入口为 `harness/run_case.py::run_case(case_dir, *, repo, out_dir, settings=None, officer=None)`；`QueueOfficer` 与终端审核员逐次显式回复，默认不批准。配置缺失先返回 `not_configured`，不创建案件或调用模型。2026-11-03 已补 `mcp_proc.py`、`simulated_officer.py`、`budget.py`、`single.py`、`seed.py`；`make run` 自动管理同库 MCP 子进程。模拟审核员只接受明确 synthetic 的独立标注、当前持久状态及逐项精确确认。单角色运行不建团队且不开放团队工具；预置只允许全新隔离评测库，不能计为实际提取。下列原始设计签名仅表示目标，实际参数以实现与 README 为准。真实模型与原生 WorkSwarm 仍未联调。

```
harness/
  settings.py      Settings（.env）：模型别名 main/reader、MCP 端口、LR_HOME、预算             【已写】
  roles.py         RoleCard、load_role、load_all、build_prompt                                【已写，测试通过】
  team_spec.py     build_team_spec(case_key, settings, var_dir) -> TeamAgentSpec              【已写，构建通过】
  mcp_proc.py      McpProcess：起停 HTTP 版 MCP 服务子进程、健康检查、只读查案件状态
  officer.py       SimulatedOfficer：按 ground_truth 回复 P5、审批 ask、确认定稿
  runner.py        run_case(...) -> RunResult：驱动团队、处理中断与用户回合、预算、超时
  trajectory.py    TrajectoryWriter：统一轨迹 JSONL
  seed.py          seed_case(case_dir, stage, inject=None)：单智能体评测的预置状态（10-agents §6）
  single.py        run_member(role_id, task_card, case_dir) -> RunResult：只跑一个成员
```

#### team_spec.py（已实现，要点）
- `agents` 按 member_name 为每个成员给一份 `DeepAgentSpec`【已核：`AgentConfigurator.resolve_agent_spec` 先查 member_name】：模型别名、`max_iterations`、MCP 端点 `/r/<role>/mcp`、Skill。
- 关闭 `enable_sys_operation`；显式传 `core.skill_use` 轨道并设 `include_tools=False`。原因【已核】：只要传了 Skill，框架默认挂的 SkillUseRail 会在没有文件系统轨道时补注册 `read_file` 与 `bash`。
- 主审额外挂 `loanreview.confirm_interrupt`（基于真实 SDK ConfirmInterruptRail；3 个 ASK 工具）。确认在首次中断冻结资源快照，真实人回复后由主机签发一次性 nonce，经私有 HTTP header 交给服务端。签发/消费时均复核参数与资源未变化。
- 提示词 = 角色卡正文 + 协议 + 本人 Skill 正文（`build_prompt(card, inline_skill=True)`）。【S7 已核：离线真实 SDK】关闭 sys_operation 时 SkillTool 无法调用 fs()，因此采用内联退路；显式空 skill rail 避免自动发现共享 Skill，模型工具列表移除不可用 SkillTool。

#### mcp_proc.py
```python
class McpProcess:
    def __init__(self, settings: Settings, lr_home: Path) -> None
    async def __aenter__(self) -> "McpProcess"
        # 子进程：python -m loanreview.mcp_server --transport http --host 127.0.0.1 --port <空闲端口>
        # 环境：LR_HOME=<本次运行目录>/lr，LR_ALLOWED_ROOTS=<数据集根>；stdout/stderr 写 <运行目录>/mcp.log
        # 健康检查：对 6 个角色端点 list_tools，数量与角色卡 tools 一致，10 秒内不通过则抛 HarnessError
    async def __aexit__(self, *exc) -> None          # 结束子进程（先 SIGTERM，5 秒后 SIGKILL）
    def case_state(self, case_id: str | None = None) -> CaseSnapshot
        # 只读打开 SQLite（mode=ro），返回 status、未决结论数、finding 列表、decision 列表、report 结论
        # 评测与运行器用它判断进度，不经过智能体
```

#### officer.py（模拟审核员）
```python
class SimulatedOfficer:
    def __init__(self, gt: GroundTruth, *, rng_seed: int = 0) -> None
    def reply_to(self, leader_text: str, state: CaseSnapshot) -> str | None
        # 1) leader_text 含“【待裁决】”：用 P5_ITEM 正则解析每项（短号、check_id）；
        #    按 gt.human_answers 匹配（check_id + 可选关键词）生成一段自然语言裁决，例如
        #    “1. F7a2 改判通过。理由：热轧卷板属于钢材类原材料。沉淀为口径。”
        #    匹配不到的项回复“F…：请补充说明后再议”，计入 officer_unmatched 指标
        # 2) 含“是否确认定稿”：回复“确认定稿”
        # 3) 其他（例如立案回执）：返回 None，表示不需要用户回合
    def approve(self, tool: str, args: dict) -> tuple[bool, str]
        # mcp_lr_decision_record：(finding, action, promote) 与本官员已答复的一致才批准，否则拒绝并给理由
        # mcp_lr_policy_activate：gt 中对应裁决 promote_to_policy=true 才批准
        # mcp_lr_report_finalize：批准
        # 每次审批写入轨迹（approval 事件），评测“未经人工的裁决”= 被拒绝的 decision_record 次数
```
答复措辞固定模板，不调用模型，保证评测可复现。

#### runner.py
```python
async def run_case(case_dir: Path, gt: GroundTruth, *, settings: Settings, out_dir: Path,
                   officer: SimulatedOfficer | None = None) -> RunResult:
    """一笔案件：起 MCP → 建团队 → 主审对话 → 处理中断与用户回合 → 收尾。
    RunResult = {case_id, status, verdict, findings, decisions, tokens_by_member, tool_calls,
                 interrupts, user_turns, wall_seconds, aborted_reason | None}"""
```
旧多轮循环设计已被 S6 源码/离线真实流探针修正：一个 `leader.stream()` 持续运行，`team.idle` 不结束流；用户回复用已核 API `leader.interact(text)` 注入。ASK 用精确 `InteractiveInput.update(interaction_id, response)` 恢复。以下只说明控制语义，实际实现和 finally 清理见 `harness/run_case.py`：
```python
async for chunk in leader.stream({"query": query}):
    trajectory.chunk(chunk)
    if chunk.type == "__interaction__":
        request = parse_exact_tool_context(chunk)  # 缺工具名、参数或交互编号则拒绝
        reply = await officer.confirm(request)   # 只接受同 interaction_id 的明确回复
        ii = InteractiveInput()
        ii.update(request.interaction_id, {"approved": reply.approved, "feedback": reply.feedback})
        await leader.resume_interrupt(ii)
    elif is_team_idle(chunk):
        reply = await officer.reply(server_state)
        if reply:
            await leader.interact(reply)
        # 无回复仍等待后续 SDK 事件，不把 idle 当完成
# 最后读取服务端状态；仅实际 decided 可称定稿完成
# finally: destroy_team + dispose + 撤销本 run 的 bearer / confirmation
```
- 超时：整个 `run_case` 包在 `asyncio.timeout(settings.case_timeout_s)` 中，超时记 `aborted_reason="timeout"`。
- 并发：评测一次只跑 1 笔（openJiuwen 状态目录按进程隔离；并发留到 v2）。
- 环境：运行前设置 `OPENJIUWEN_HOME=<out_dir>/oj`，框架文件不落在仓库里【已核：框架按该变量定位 .agent_teams】。

#### trajectory.py（轨迹 JSONL，一行一个事件）
```json
{"t": 12.31, "kind": "tool_call", "member": "payment_reviewer", "tool": "mcp_lr_checks_run",
 "args_sha": "9f2c…", "ok": true, "err": null, "tokens_in": 18234, "tokens_out": 311}
```
`kind ∈ {llm, tool_call, tool_result, message, task_event, interaction, approval, user_turn, abort}`。
来源有两路：框架流块（成员、工具调用、令牌数）与 MCP 审计表 `tool_call`（服务端视角，含错误码）。评测以 MCP 审计表为准，流块用于令牌与消息统计。

### 6.2 单智能体运行（单个角色的评测）
`single.py::run_member(role_id, task_card, case_dir)`：`seed_case` 预置到该角色开工前的状态 → 用该成员的 `DeepAgentSpec` 单独构建智能体（不建团队）→ 以 P1 任务卡为 query 运行 → 返回其工具调用与结果。团队工具不可用，`member_complete_task` 由运行器以“读取最终回复”代替。

---

## 7. 失败处理

| 情况 | 谁发现 | 处理 |
|---|---|---|
| 工具返回 `ok=false` | 调用方智能体 | 按 hint 修正重试；同一操作连续 3 次失败停止并写进 P2 |
| E_DEPENDENCY（缺字段） | 审查员 | P3 请 doc_clerk 补录，补录后重跑 |
| 复核 2 轮未通过 | 框架 → 主审 | 主审把相关结论 `finding_escalate`（§2.1） |
| 成员超过迭代上限 | 框架 | 任务失败事件；主审 `update_task` 让其重做一次，再失败则把该任务范围内无结论的检查项逐个 `finding_escalate` |
| MCP 服务不可用 | 任一成员 | 报告主审；主审告知用户并停止 |
| ask 被拒 | 主审 | 询问用户原因，不重试 |
| 预算 / 超时（仅 SDK） | 运行器 | 取消团队，结果标记 aborted，评测计为失败 |

---

## 8. 备选方案 B：SwarmFlow

文件 `flows/loan_review.py`，结构：`META`（纯字面量：名称、描述、6 个阶段）+ `async def run(args)`。
- 阶段：单据录入 → 批复条件 → 并行审查（`parallel([...])`）→ 条件收尾 → 人工裁决（`human(..., schema=Adjudication)`）→ 意见书。
- 每步 `agent(prompt, schema=StepResult)`；prompt 用 P1 任务卡格式，要求 worker 加载对应角色 Skill，actor 填角色 id。
- 加载器约束【已核】：META 纯字面量；禁止 time/random/datetime/uuid；`agent()` 的 options 只允许 model、timeout、isolation、agent_type。
- 离线验证【已核】：`scripts/flow_smoke.py` 用 `MockBackend` 跑完 6 个阶段并返回结构化结果。
- 【待测 S8】：worker 是否带着 MCP 工具与 Skill；`human()` 在 WorkSwarm 中如何呈现给用户；复核需要时在并行审查后插入 `verify(reviewers=[Reviewer(kind="verdict", prompt=...)], threshold=0.85)`。

---

## 9. 待实测清单（ORC-T1 冒烟逐项回填）

| # | 问题 | 怎么测 | 不成立时的退路 |
|---|---|---|---|
| S1 | WorkSwarm 的 Skill 安装目录与 config.yaml 中 MCP、权限、上下文、演进的键名 | 安装后在 WorkSwarm 中问“列出你的技能和工具” | 按实际键名改 §5.2 片段 |
| S2 | WorkSwarm 能否按成员限定可见的 MCP 工具 | 让 doc_clerk 列出工具 | 依赖服务端护栏（第 3 层），评测“越权调用被拒次数” |
| S3 | `permissions.tools` 的 ask 对 MCP 工具生效、弹窗内容可读 | 让主审调用 `mcp_lr_report_finalize` | 改用服务端二次确认：工具先返回确认码，主审把确认码交给用户，用户回复后再调用 |
| S4 | 团队 Skill 能否让主审按角色 id 组建成员并挂 Skill | 用团队 Skill 发起一次审核，看成员名与 Skill | 手工预建成员（§5.3） |
| S5 | 任务完成后的成员能否继续收消息（补录回路） | contract 阶段让审查员给 doc_clerk 发 P3 | 主审重开一个 `docs_fix` 任务给 doc_clerk |
| S6 | 【已核：真实流循环 + 显式协调替身】idle 继续等待，completed 哨兵关闭 | `spikes/sdk_stream_probe.py`、stream 测试 | 使用真实 `leader.interact(text)`；真实模型团队结束行为仍待联调 |
| S7 | 【已核：离线真实 SDK】禁用 sys_operation 后 SkillTool 读取失败，缺 fs() | `tests/harness/test_team_spec.py` 保留失败断言 | 已采用 `build_prompt(card, inline_skill=True)`，只内联本人 Skill |
| S8 | SwarmFlow worker 是否带 MCP 工具与 Skill；`human()` 的呈现 | `run_workflow` 接真实后端跑 1 笔 | 方案 B 仅用于 SDK 评测对照 |
| S9 | 【已核：真实 SDK 序列化与确认 rail】包含工具名、调用 id、参数 | `test_confirmation.py`、真实 SDK HTTP nonce 回归 | 缺上下文直接拒绝；不提供一律批准退路。WorkSwarm 原生审批侧通道仍待测 |
