# 中文实践草稿：团队成员按角色裁剪 MCP 工具

候选上游路径：`docs/zh/2.开发指南/智能体团队/按角色裁剪MCP工具.md`。本文尚未发布；示例针对 `openjiuwen==0.1.22`，构造及鉴权选择已离线验证，没有把模型任务结果作为验证依据。

## 场景与权限划分

文档审核团队中，录入成员读取原文并提交字段，复核成员执行检查，主审汇总和处理人工裁决。若所有成员连到同一个完整工具目录，工具说明、选择范围和凭据权限容易混在一起。

可采用每个成员独立 HTTP 端点、每次运行独立角色能力令牌的方式。路径负责裁剪发现范围，服务端认证负责实际权限，角色提示词负责协作分工。三者各有作用，提示词和 `actor` 参数都不能替代认证。

| 成员示例 | MCP 端点 | 可发现的业务能力 |
| --- | --- | --- |
| `reader` | `/r/reader/mcp` | 材料目录、原文页、字段提交 |
| `reviewer` | `/r/reviewer/mcp` | 已提交事实、检查、报告草稿 |

服务端收到每次 `tools/call` 时，都应由 bearer 解析真实 `run_id / case_id / role`，核对工具所属角色和目标案件。即使客户端直接请求别的端点、伪造 `actor` 或跳过 `tools/list`，也不能获得权限。本文配套示例只演示 SDK 端绑定；服务端的签发、撤销、案件授权需要业务宿主实现，不能把示例 token 用于生产。

## 分开 server name 与 server ID

`McpServerConfig.server_name` 是模型工具命名空间。若设置为 `review`，服务端的 `page_get` 在模型侧对应 `mcp_review_page_get`。团队成员可共享这个容易理解的前缀。

`server_id` 是运行时资源身份，须按运行和角色区分，例如 `review:<run_id>:reader`。不要仅使用 `reader` 作为跨案件的全局 ID；`Runner.resource_mgr` 和 callback framework 都是进程级资源。一个 Web 进程同时运行两案时，两个运行即使角色名相同，也必须拥有不同 ID、不同 bearer、各自的清理范围。

配套 `role_mcp_binding.py` 的配置部分使用真实 0.1.22 API：

```python
from openjiuwen.core.foundation.tool import McpServerConfig

reader_mcp = McpServerConfig(
    server_name="review",
    server_id=f"review:{run_id}:reader",
    server_path=f"{trusted_origin}/r/reader/mcp",
    client_type="streamable-http",
    auth_headers={},
    auth_query_params={},
)
```

`trusted_origin`、`run_id` 与角色卡都由宿主确定，不能来自模型生成的工具参数。bearer 不写进 `McpServerConfig`，避免规范序列化时带出凭据。

## 用可信鉴权 callback 绑定凭据

配套示例 `RoleBindings` 接收宿主已签发的角色 token，在 `ToolCallEvents.TOOL_AUTH` 回调中按完整 `auth_config.tool_id` 找到对应 provider；不属于本运行的 ID 返回 `None`。`EndpointBearer` 同时核对 scheme、host、port 和角色路径，检查通过才注入 Authorization header。

```python
bindings = RoleBindings(run_id, trusted_origin, {
    "reader": reader_capability,
    "reviewer": reviewer_capability,
})
await bindings.register()
try:
    reader_mcp = bindings.specs["reader"]
    reviewer_mcp = bindings.specs["reviewer"]
    # 将每个配置只装入对应成员的 DeepAgentSpec.mcps。
finally:
    await bindings.close()
```

0.1.22 的 `StreamableHttpClient` 取回调返回列表中最后一个成功的 auth provider。因此示例使用 `priority=-1000`，在 SDK 默认空 header callback 之后执行。这是已验证版本的接口行为，升级时应重验。模型工具权限 Rail 的执行顺序与 auth callback 是不同机制，不应因此降低业务权限守卫的优先级。

关闭时只 unregister 自己的 callback、删除自己的 server IDs。不要为结束一个案件调用进程级“删除全部 MCP server”，否则会影响并行运行。

## 每个成员使用自己的 DeepAgentSpec

在 `TeamAgentSpec.agents` 中，以成员 `member_name` 为 key 设置对应 `DeepAgentSpec`，每个对象的 `mcps` 只含该成员的配置。`LeaderSpec.member_name` 和 `TeamMemberSpec.member_name` 使用同一份角色卡标识，避免另抄一份身份映射。

```python
from openjiuwen.harness.schema.deep_agent_spec import DeepAgentSpec, RailSpec

def member_spec(trusted_model, role_mcp):
    return DeepAgentSpec(
        model=trusted_model,
        mcps=[role_mcp],
        enable_sys_operation=False,
        enable_read_image_multimodal=False,
        enable_skill_discovery=False,
        enable_async_subagent=False,
        enable_subagent_runtime=False,
        add_general_purpose_agent=False,
        rails=[RailSpec(type="core.skill_use", params={
            "skills_dir": [], "include_tools": False,
        })],
    )

agents = {
    "reader": member_spec(reader_model, bindings.specs["reader"]),
    "reviewer": member_spec(reviewer_model, bindings.specs["reviewer"]),
}
```

示例的 `trusted_model` 是宿主提供的 `TeamModelConfig`。这里没有启用文件系统、Shell、自动子代理或共享 Skill 自动发现。0.1.22 默认图片能力探测也显式关闭，防止示例引入额外模型请求。若业务要启用这些能力，应单独配置其权限和用量记录。

团队中还可能存在临时 reviewer/challenger 或 fallback teammate。未绑定明确角色的成员应使用无业务 MCP 的默认配置，不能继承主审凭据。服务端仍须以真实能力令牌检查权限，避免仅靠模型侧裁剪。

## 人工确认与服务端副作用

裁决、激活策略、定稿等操作不能因为“只有主审看得到”就自动授权。应由可信宿主把真实人工回复绑定到当前 `interrupt_id`、工具调用、完整参数和待操作资源版本，再签发一次性授权。模型参数中的 `approved=true` 不构成人工批准；缺少可信确认通道的普通 stdio 接入应拒绝这些副作用。

本文没有实现通用审批服务，也没有把 SDK 原生“记住允许”当作业务签批。具体审批通道与凭据生命周期需由宿主实现。

## 验证边界

配套 `test_role_mcp_binding.py` 使用真实 SDK callback framework 和 auth provider 选择代码，验证两个运行、两个端口、各自角色 token、错误端点拒绝和配置序列化不含 bearer。全程没有 HTTP 请求和模型调用。

下游应用另有真实本地 HTTP 测试：端点只列出角色工具、越角色/越案拒绝、凭据撤销后不再产生业务副作用。部署后的服务端鉴权和真实模型调度仍应单独验证；通过示例单测不能替代这些验收。

可结合已有的 [Team 权限护栏](https://github.com/openJiuwen-ai/agent-core/blob/585bc7bc02f9cae1fe8b3819106ec8ed2b76b106/docs/zh/2.%E5%BC%80%E5%8F%91%E6%8C%87%E5%8D%97/%E6%99%BA%E8%83%BD%E4%BD%93%E5%9B%A2%E9%98%9F/Team%E6%9D%83%E9%99%90%E6%8A%A4%E6%A0%8F.md) 文档理解模型侧守卫与服务端认证的分工。
