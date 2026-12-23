# 元信息与运行接口来源

检视日期：2026-12-07。未安装/修改官方仓库，未发布资产。

- [官方 Agent 资产文档](https://github.com/openJiuwen-ai/skillhub/blob/a74bed0b35f9e00fa7f87737702b122b36b17dd5/docs/zh/5.%20%E5%BC%80%E5%8F%91%E6%8C%87%E5%8D%97/Agent%E8%B5%84%E4%BA%A7.md)：裸包、package_type、角色、版本、stdio command 与凭据字段规则。
- [官方 connector token-schema 示例](https://github.com/openJiuwen-ai/jiuwenswarm/blob/b3d386073a79961fb66364475321af19873d00d0/connectors/baidu-netdisk/token-schema.json)：fields/key/label/type/required 结构。未复制其文案或凭据。
- [官方专家团示例](https://github.com/openJiuwen-ai/jiuwenswarm/blob/b3d386073a79961fb66364475321af19873d00d0/jiuwenswarm/resources/agent/workspace/plugins/agent_groups/designer/manifest.json)：agents 名称数组及 leader 子目录结构。
- [官方插件 Rail 示例](https://github.com/openJiuwen-ai/jiuwenswarm/blob/b3d386073a79961fb66364475321af19873d00d0/tests/fixtures/ttse_plugin/manifest.json)：rails.file/class 声明。
- 实际 SDK `openjiuwen==0.1.22` 的 `harness.rails.interrupt.confirm_rail.ConfirmInterruptRail.resolve_interrupt`、`interrupt_base` 结果类、`agent_teams.workflow.engine.run_workflow/MockBackend`。独立严格确认 Rail 是本项目实现，不声称为 SDK 已提供的严格模式。

本地规范输入：`agents/roles/*.md`、六角色 Skill、`flows/loan_review.py`、`schemas/tool_io.py`、`mcp_server/__main__.py`。`ecosystem/build_assets.py` 生成资产副本；SDK 并没有安装本项目的 `loanreview` 命令。
