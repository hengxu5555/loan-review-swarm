# 05 MCP 工具：loan-review

蜂群成员的全部业务能力都来自这个 MCP 服务。它也是“护栏”所在：**能做什么、不能做什么，在服务端用代码强制，不靠提示词自觉。**

- 实现：`src/loanreview/mcp_server/server.py`（FastMCP 3.x，随 openjiuwen 安装）
- 启动：`python -m loanreview.mcp_server` → `mcp.run(transport="http", host="127.0.0.1", port=8765, path="/mcp")`
- 蜂群接入：`McpServerConfig(server_name="loan-review", server_path="http://127.0.0.1:8765/mcp", client_type="streamable-http")`
- 调试：在 Claude Code / Cursor 中把同一地址配置为 MCP 服务，可手动调用任一工具；`tests/integration/test_mcp_tools.py` 用 FastMCP 内存客户端测试。

## 5.1 身份

MCP 请求本身不携带“是哪个成员在调”。约定：所有写工具与 `rules_run`、`semantic_judge` 都有必填参数 `actor`（member_name）。
服务端校验 `actor` 属于本案团队成员，并按 `CheckSpec.owner_role` 做职责边界检查；所有调用写 `tool_call` 审计表。
提示词里已要求成员填写自己的 member_name；填错会收到明确的错误信息。

## 5.2 工具清单

### 只读工具

| 工具 | 参数 | 返回 | 说明 |
|---|---|---|---|
| `case_overview` | case_id | 案件信息、基准日、单据列表（doc_id、类型、文件名、页数、分类置信度、版本标签） | 每个成员第一步调用 |
| `checks_list` | owner? | `CheckSpec[]` | 不传 owner 返回全部 |
| `doc_get_fields` | doc_id | `ExtractedField[]` | |
| `doc_get_text` | doc_id, page | 该页文本块（含 bbox）与拼接文本，≤ 8000 字 | 调查原文用 |
| `evidence_get` | finding_id | Finding + 每条证据前后各 200 字上下文 + 页图地址 | |
| `conditions_get` | case_id | 批复中识别出的“条件”候选段落（按版式规则切分）及证据 | 只给批复条件解析员 |
| `findings_list` | case_id, only_open=false, group? | 当前结论视图（已排除被 supersede 的） | `only_open` 只返回 fail/warn/needs_human |
| `policy_search` | check_id | 该检查项的 ACTIVE 口径 | |
| `decisions_list` | case_id | `HumanDecision[]` | 主审在人工裁决后读取 |

### 计算与写入工具（带护栏）

| 工具 | 参数 | 行为 | 护栏 |
|---|---|---|---|
| `conditions_save` | case_id, actor, conditions: `ApprovalCondition[]` | 覆盖保存本案批复条件 | 仅 `condition_analyst`；≤ 30 条；每条证据的 doc_id 必须属于本案且页码在范围内；`bound_check_id` 必须是已注册检查项 |
| `rules_run` | case_id, actor, check_ids | 运行确定性检查 + 口径叠加，写库，返回结论 | 每个 check_id 的 `owner_role == actor`；只接受 deterministic 检查项；结果按 (case, check, facts_hash, policy_version) 缓存，重复调用不产生重复记录 |
| `semantic_judge` | case_id, actor, check_id | 运行语义检查 + 口径叠加 | owner 校验；只接受 semantic/visual；置信度低于阈值自动为 needs_human |
| `findings_annotate` | finding_id, actor, note, suspected_extraction_error=false | 追加调查说明 | **不能改状态**；note ≤ 1000 字 |
| `findings_escalate` | finding_id, actor, reason | 新建一条 needs_human 结论 supersede 原结论 | BLOCKER 级且引擎判 fail 的项不改状态，只加入人工队列（防止借升级规避 fail） |
| `policy_propose` | decision_id, actor | 由人工裁决起草口径草案（LLM 生成 DSL），状态 PROPOSED | 只能起草，不能生效；目标检查项必须 `policy_eligible` |
| `report_draft` | case_id, actor, summary | 写摘要；用 `derive_verdict` 推导结论；返回 verdict、待补材料、各状态计数 | 仅 `chief_reviewer`；存在未裁决项时 verdict 必为 escalate |
| `report_render` | case_id, actor | 渲染意见书 Markdown（与 HTML），返回路径 | 仅 `chief_reviewer` |

### 不通过 MCP 暴露的操作

人工裁决记录、口径生效/退役、案件状态迁移、发票登记簿写入——只能经 Web 工作台 → API 完成，蜂群无权调用。

## 5.3 实现骨架

```python
# src/loanreview/mcp_server/server.py
from fastmcp import FastMCP
from loanreview.mcp_server.guards import require_owner, require_member, audited
from loanreview.schemas import ApprovalCondition, CheckSpec, Finding

mcp = FastMCP("loan-review")

@mcp.tool
@audited
def checks_list(owner: str | None = None) -> list[dict]:
    """列出检查项。owner 为成员名时只返回该成员负责的检查项。"""
    specs = registry.all_specs().values()
    return [s.model_dump(mode="json") for s in specs if owner is None or s.owner_role == owner]

@mcp.tool
@audited
def rules_run(case_id: str, actor: str, check_ids: list[str]) -> dict:
    """运行你负责的确定性检查项，返回结论列表。不能运行别人负责的检查项。"""
    require_member(case_id, actor)
    for cid in check_ids:
        require_owner(cid, actor)          # 违反时抛 ToolError，信息里写明该项归谁
    findings = engine.run_deterministic(case_id, check_ids)   # 内部完成口径叠加与写库
    return {"count": len(findings), "findings": [f.model_dump(mode="json") for f in findings]}

if __name__ == "__main__":
    mcp.run(transport="http", host="127.0.0.1", port=8765, path="/mcp")
```

- 工具 docstring 就是模型看到的描述：第一句写“做什么”，第二句写“不能做什么”。
- 工具抛 `fastmcp.exceptions.ToolError` 返回可读错误，不要返回堆栈。
- 每个工具的入参出参都用 `schemas/` 中的模型校验，`model_dump(mode="json")` 输出。

## 5.4 测试要求

`tests/integration/test_mcp_tools.py` 至少覆盖：
1. `rules_run` 以非 owner 身份调用 → 报错且不写库。
2. `findings_annotate` 不改变状态。
3. `findings_escalate` 对 BLOCKER fail 不改状态但进入人工队列。
4. `conditions_save` 证据指向不存在的 doc_id → 报错。
5. `report_draft` 在有 needs_human 时返回 escalate。
6. 同一 `rules_run` 调用两次，`finding` 表行数不变。

## 5.5 2026-10-22 身份与实现修订

原5.1自报actor约定不足以鉴权。本地HTTP MCP使用至少32字符的服务端配置令牌，将身份绑定为(case_id,actor)；工具actor必须与该绑定一致，所有跨案读取/越权写入拒绝。
本轮实现case_overview/checks_list/findings_list/rules_run/semantic_judge/findings_annotate/findings_escalate/conditions_save/report_draft/report_render。其他便利查询、分页及多成员令牌分发属于后续接入工作。不会在无鉴权下启动MCP。
MCP不开放人工裁决、口径批准、状态迁移或发票占用。完整蜂群能力在每成员身份隔离实测前保持关闭。

## 2026-10-23 工具与运行修订

17项工具已实现，包括原5.2全部查询/计算/草案接口。字段、发现、口径、裁决查询支持offset/limit，limit≤50；原文每次≤8000字。返回next_offset；工具只读取凭据绑定的案件。
API内嵌MCP位于`http://127.0.0.1:8000/mcp/`，每名成员每次运行获得独立随机凭据；数据库只保存哈希和有效期。SDK身份回调在内存注入凭据，调用actor参数只能与绑定角色相同，临时复核成员不继承MCP权限。静态单角色MCP仍供单独调试。
蜂群写入独立暂存库。完成覆盖闸门后原子合并；异常回退撤销凭据，原案件不吸收暂存内容。所有调用审计仍留主库。人审后只允许读/调查/摘要，不能重跑检查绕过裁决。
conditions_save保留全部候选原文且校验页码/坐标；未验证条件不得随意绑定一个已通过规则，也不能标成不影响放款的分类；检查开始后不能修改条件。语义计算不持有SQLite写锁，提交时重验事实和状态。

独立复核加固：已有服务端条件的编号、原文、分类、材料要求、规则绑定和证据必须保持一致，解析置信度只能降低；新增条件只能作为未绑定的放款前人工核验项。条件保存与正式合并均执行此校验。C-APR-002缓存包含当前绑定结论版本，计算期间依赖变化拒绝写入；完整提交前在暂存写锁内刷新依赖并封存，保留历史替代链、调查注释和明确人工升级，意见书据当前结论重新推导。服务启动时撤销所有上一进程签发的蜂群凭据（含已完成运行），已保存的审核结果不受影响。
