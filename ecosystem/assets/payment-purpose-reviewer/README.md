# 用途与受托支付审查专家

固定角色 payment_reviewer，人设和 lr-payment 方法直接来自当前角色规范。输入为已录入字段、真实文档和同案共享run；输出为本角色 C-USE-001~007/C-DATE-001 工具结论、证据及人工缺口。不能替doc_clerk改字段，不能自己提交批准。

本包含 persona、Skill、固定 --role payment_reviewer 的连接器。先按 loan-document-clerk/README 或 loan-review-mcp/README 创建一次共享session，再将同一 LR_SESSION_DIR 分配给各专家；本专家只读取 payment_reviewer.json。不得为每位专家再次 prepare。模型自报 actor 不能替代 host 凭据。

依赖完整 loan-review-swarm 源码和其锁定依赖（SDK0.1.22），使用前配置 LR_PYTHON/LR_REPO_ROOT/LR_SESSION_DIR 的真实绝对路径。角色连接示例：

```bash
PYTHONPATH=src python ecosystem/assets/loan-review-mcp/scripts/shared_runtime.py serve \
  --role payment_reviewer --grant-file var/expert-session/session/grants/payment_reviewer.json
```

此命令通过stdio等待MCP客户端，不输出凭据；未提供可信host grant则停止。通用共享连接器显式禁用判定模型，语义检查按现有保守路径进入人工；真实模型由主线可信Harness/Web宿主提供。原生安装、模型审查和草稿录屏尚未完成。extended本地探针验证与doc_clerk连接相同case/run、工具裁剪、跨案拒绝和撤销失效。
