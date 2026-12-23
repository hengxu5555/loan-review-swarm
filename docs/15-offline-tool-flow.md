# 六角色本地验证与安装预览

当前主线是六角色 SDK 团队。`flows/loan_review.py` 是 SwarmFlow 备选编排；两者不串联运行。以下检查不调用真实模型，也不证明 WorkSwarm 桌面端已验收。

## 两种验证范围

| 运行方式 | 实际执行 | 未验证内容 |
|---|---|---|
| `scripts/flow_smoke.py`，`sdk_flow_mock` | 已安装 SDK 的严格流程加载器、六阶段、人工等待/答复分支、裁决后按 owner 刷新过期检查 | 模型、MCP 调用、人审、业务结论、报告文件 |
| `scripts/agent_service_smoke.py`，`scripted_roles_real_tools` | 六个角色 principal、真实 25 工具服务、逐页原文和字段引用校验、规则、条件、口径、隔离数据库与报告文件 | 模型提取质量、自然语言任务分工、桌面端确认桥、签章真伪 |

第二种使用合成 `dev-001` 的实际 PDF。脚本从 `doc_read` 的文本行和 `field_spec` 提取明确标签值，不读答案；无法定位的字段提交 `null`。它不适用于任意版式：材料清单超出单页、正文被截断、标题未知或字段引用失败时停止。金额按规格优先采用原文大写，同时保留大小写引用。

模拟审核员身份在轨迹中明确标记。未确认的 `decision_record`、`policy_activate`、`report_finalize` 均应拒绝；确认凭据由可信本地宿主签发，一次性绑定实际参数。签章未核验项使用 `REQUEST_DOCS`，不把未知视为通过。此脚本不能替真实审核员批准贷款。

```bash
PYTHONPATH=src:. uv run python scripts/flow_smoke.py --with-human --out /tmp/loan-flow.json
PYTHONPATH=src:. uv run python scripts/agent_service_smoke.py --out /tmp/loan-tools-fresh
uv run pytest tests/unit/test_loan_flow.py tests/integration/test_agent_service_smoke.py -q
```

真实工具脚本的输出目录必须没有已有 `smoke.db`，默认自动创建临时目录。输出包含 `result.json`、`trajectory.jsonl`、隔离数据库及 `var/reports/` 下的 Markdown/HTML。轨迹不记录凭据。

2026-10-23 最终本地回归：11 份 PDF、90 个接受字段、1 个明确未知字段；12 个人工待办全部经标记为 synthetic 的审核员逐项裁决，最终为 `approve_after_docs`。25 个工具均有成功调用，三个需确认工具还覆盖无确认拒绝。另验证越角色拒绝、越案件口径提案/激活拒绝、已开始运行的口径快照不变、新运行获得已激活口径。这些是协议与规则闭环结果，不是模型准确率指标。保存结果见 [result.json](../var/agent-smoke-20261023-verified/result.json)。

## 七包安装

默认只预览，不创建目标目录。实际复制必须同时指定 `--apply` 和目标工作区；现有包和可见性文件会备份。旧调试包 `lr-conditions` 不属于新版七包。

```bash
PYTHONPATH=src:. uv run python scripts/install_skills.py --destination /tmp/loan-workspace
PYTHONPATH=src:. uv run python scripts/install_skills.py --destination /tmp/loan-workspace --apply
```

目标中的内容为 `skills/` 与 `skills-visibility.json`。脚本先校验角色卡、团队生成产物和 Skill 格式；不安装 WorkSwarm、不修改 MCP 配置。本轮仅在临时测试工作区验证复制与备份，未写用户全局技能目录。

## 经验回写

`pull_evolutions.py` 默认读取显式给定的运行时 `skills` 目录并展示预览、完整经验和摘要。`applied` 是 SDK 字段，不是人工批准凭据；需要操作者明确审阅后，携预览摘要回写。来源变化会使摘要校验失败。

```bash
PYTHONPATH=src:. uv run python scripts/pull_evolutions.py --source /tmp/runtime-workspace/skills
PYTHONPATH=src:. uv run python scripts/pull_evolutions.py --source /tmp/runtime-workspace/skills \
  --apply --reviewer '实际审阅人' --expected-digest '上一步的digest'
```

只允许追加式方法/表述经验。SDK 记录原样保留，另记 `operator_import_review` 审阅回执；现有记录被删除或改写时停止，避免自动覆盖历史。脚本不改规则、口径、角色权限或 `SKILL.md`，也不会制造模型来源。当前仓库没有实际 SDK 演进经验；测试只在临时目录使用显式 synthetic 夹具。Git 提交和真实桌面端批准回写仍待实际环境验收。

## 剩余验收

真实模型配置后，仍需验证六角色任务交接、真实中断确认、模型字段/语义质量，以及 SwarmFlow 真实后端调用。WorkSwarm 端的安装发现、成员工具可见性和确认回调也需单独实测。安装预览、MockBackend 与脚本审核员结果不能替代这些验收。
