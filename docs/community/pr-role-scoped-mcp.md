# docs(agent-teams): 增加成员按角色裁剪 MCP 的中文实践

状态：**未发布的 PR 正文草稿**，没有伪造 issue 编号或合入状态。

团队共用一个 MCP 完整目录时，成员容易获得无关的工具说明；如果共享凭据，又会把“工具可见范围”误当作真实权限。新增中文实践说明每个成员独立端点、每运行/角色独立 server ID、服务端角色能力令牌与可信 auth callback 的配合方式，并解释模型侧 `mcp_<server_name>_<tool>` 名称。

拟增加：

- `docs/zh/2.开发指南/智能体团队/按角色裁剪MCP工具.md`：本文正文草稿为 `role-scoped-mcp-guide.md`。
- 对应小型 Python 示例：`role_mcp_binding.py`，不含真实凭据或业务案件。
- SDK callback 离线回归：`test_role_mcp_binding.py`。
- 在现有团队文档目录增加入口链接，具体位置待维护者确认；本地草稿没有直接修改上游索引。

验证：在 `openjiuwen==0.1.22` 的真实 callback framework 下，双运行、角色凭据、端点约束和无凭据序列化用例通过。没有请求模型，示例不包含完整 MCP 服务端和真实团队端到端执行，因此不声称验证了实际模型调度或生产授权系统。

审阅关注：

- server name 与全局资源 ID 分工是否符合现有团队文档惯例。
- 是否应把 0.1.22 的 callback priority 注意事项移到 MCP 通用文档。
- 示例路径、开发者指南入口及服务端鉴权示意是否需要按维护者标准调整。

基线为 2026-12-07 核对的 develop `585bc7bc02f9cae1fe8b3819106ec8ed2b76b106`，参见 [固定 commit](https://github.com/openJiuwen-ai/agent-core/commit/585bc7bc02f9cae1fe8b3819106ec8ed2b76b106)。按官方贡献流程，实际发布前须由作者确认 AtomGit 目标、作者身份与 CLA；本草稿不执行 commit、push、issue 或 PR。
