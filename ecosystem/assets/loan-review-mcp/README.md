# lr 本地 MCP 连接器

输入：可信负责人预先创建的一案一 run、固定角色私有 grant 和材料白名单。输出：按真实角色权限裁剪的 MCP 工具及统一 `{ok,data|error}` 响应。`tools.json` 是生产 25 工具的 JSON Schema，`roles.json` 是各角色可见集，不代表每个角色能使用所有工具。

依赖完整项目源码与其锁定依赖；本地实测 SDK 0.1.22。仅安装 openJiuwen 不会安装 loanreview。源码包必须保留 agents、skills、field specs 等资源，不支持只复制 wheel 后丢失外部资源。

## 一案六角色共享运行

可信负责人在项目根运行（仅使用自己的合成目录，示例路径须替换）：

```bash
PYTHONPATH=src:. python ecosystem/assets/loan-review-mcp/scripts/shared_runtime.py prepare \
  --case-path /absolute/synthetic-case --review-date 2026-12-09 \
  --state-dir /absolute/new-private-session
```

该命令只创建一次 case/run 和六份 grant。`--state-dir` 必须是新目录，实际 `LR_SESSION_DIR` 为其下的 `session/` 绝对路径。新目录为 0700，grant 为 0600，公共 session.json 不含 token。写盘失败会撤销本次新 grant 并将 run 标记失败。不要分享或打包私有 session 目录。

默认 `mcp.json` 调用真实 `shared_runtime.py serve --role ... --grant-file ...`。填写 `token-schema.json` 中 Python、源码根、session 目录和固定角色；每个成员使用同一 session 目录和自己的角色。六角色为 chief_reviewer、doc_clerk、condition_analyst、completeness_reviewer、contract_reviewer、payment_reviewer。专家与专家团嵌套连接器已固定角色，不允许由模型改 actor 推断权限。

连接只复用现有 case/run；每次工具调用重新校验绑定和撤销状态，失败不会另开运行。负责人可结束授权：

```bash
PYTHONPATH=src:. python ecosystem/assets/loan-review-mcp/scripts/shared_runtime.py revoke \
  --grant-file /absolute/new-private-session/session/grants/chief_reviewer.json
```

`mcp.standalone.json` / `token-schema.standalone.json` 保留旧的单角色新 run 模式，不能并启六份作为同案团队。基础探针验证此旧入口；扩展探针验证实际六个 stdio 进程共享一个 run。

## 验证与边界

```bash
PYTHONPATH=src:. python ecosystem/probes/extended.py --out var/ecosystem/new-extended
```

共享连接器默认禁用工具模型、云 OCR 和经验生成。本地接线没有通用原生宿主的可信人审侧信道，`decision_record`、`policy_activate`、`report_finalize` 必须拒绝无确认请求；不能在模型参数中添加批准标记。真实模型和人工定稿使用项目可信 Harness/Web 主线。

本地实际 MCP 接线不等于 JiuwenSwarm 原生安装、模型审查或一案到草稿已经验收；这些状态保持未验证。stdout 仅用于 MCP 协议，私有 grant 不进入示例、日志或源包。
