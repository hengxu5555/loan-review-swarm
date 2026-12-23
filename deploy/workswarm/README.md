# WorkSwarm 对接状态

七个 Skill 的构建、校验、安装预览和显式安装脚本已实现；默认不写全局工作区。

```bash
make check-skill
uv run python scripts/install_skills.py --destination /明确的/工作区
# 检查输出后，实际安装使用同一命令加 --apply。
make install-mcp
```

`print_mcp_config.py` 输出带本机绝对路径的单角色 stdio 模板。它不是六角色一键部署成果。
本环境未进行 WorkSwarm 桌面实机联调，原 ZIP 的配置键名/工作区路径仍须核验。

当前 SDK 路径已经按角色连接 `/r/<role>/mcp`，具备运行凭据和可信确认桥。
通用 stdio 进程必须固定 `--role` 和 `--case-path`；它没有能够证明人工点击的确认侧信道，三项 ASK 操作默认拒绝。
仅在 WorkSwarm 配置里写 `ask` 或让模型传入“已批准”都不足以让服务端接受裁决。
后续接入应将宿主真实交互 ID、原始参数与资源快照交给可信确认签发器，不开放模型可调用的签发工具。

不要将权限降低为信任模型自报 actor 来绕过该对接差异。安装脚本只复制包及可见性配置，不安装 WorkSwarm 或自动合并其配置。
