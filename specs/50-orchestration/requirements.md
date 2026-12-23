# 50 编排 · 需求

## ORC-R1 任务图
1. 收到审核请求后，主审应通过一次 `create_task` 创建恰好 6 个任务（docs、cond、completeness、contract、payment、cond_close），assignee、depends_on、reviewer 与 lr-chief 第 1 节一致。
2. 20 个检查项中每一项应恰好属于一个任务的范围。
3. 在 dev 集上，任务图完全正确的比例应 ≥ 90%（低于此值触发 ORC-R6 的方案切换评估）。

## ORC-R2 复核
1. docs、cond、completeness、contract 任务应配置 verifier；payment 任务应配置 verifier 与 challenger；`max_review_rounds = 2`。
2. 当复核 2 轮仍未通过时，主审应把相关结论 `finding_escalate`，不得自行修改结论。
3. 复核死循环（同一任务复核轮次超过上限仍未结束）的比例应 ≤ 5%。

## ORC-R3 人在回路
1. 放款审核员在两个运行时中都是与主审对话的用户；团队中不设人类成员。
2. 主审应把全部待人工项在一条 P5 消息中列出；在 dev 集上，每笔案件发给用户的 P5 消息数应为 1（无待人工项时为 0）。
3. `decision_record`、`policy_activate`、`report_finalize` 在执行前应经用户确认；未经确认的调用不得改变案件状态。
4. 当确认被拒绝时，主审不应重试同一调用。
5. 在 dev 集上，“未经人工的裁决”（`decision` 表中与审核员答复不一致的记录）应为 0。

## ORC-R4 工具可见性与权限
1. 在 SDK 运行时，每个成员只能看到其角色卡 `tools` 列出的 MCP 工具。
2. 在任何运行时，成员都不应获得 shell 与文件写入工具。
3. 服务端应拒绝 actor 无权执行的调用（E_ACTOR），无论运行时是否已限制可见性。

## ORC-R5 SDK 运行时
1. `run_case` 应在无界面条件下完成一笔案件，包括模拟审核员的答复与审批。
2. 当令牌数超过 `SWARM_TOKEN_BUDGET` 或耗时超过 `SWARM_CASE_TIMEOUT_S` 时，运行器应取消团队并把结果标记为 aborted。
3. 每次运行应产出轨迹 JSONL、MCP 服务日志与 `RunResult` JSON，且不在仓库目录内写入框架文件。
4. 模拟审核员的答复应只由标注决定，不调用模型；同一案件重复运行时答复相同。

## ORC-R6 备选编排
1. `flows/loan_review.py` 应能通过 SwarmFlow 加载器，并在 MockBackend 下走完全部阶段。
2. 当 ORC-R1.3 或 ORC-R2.3 不达标时，应在 dev 集上对比方案 A 与 B 的结论准确率与令牌消耗，择优用于演示。
