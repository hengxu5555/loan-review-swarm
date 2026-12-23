# 放款审核蜂群：openJiuwen 生态使用与贡献

团队：奔向AGI。日期：2026-12-09。固定 SDK：0.1.22。本报告按实际调用与本地验证记录状态；Hub、issue、PR 尚未对外发布，未填造链接或审核记录。

## 核心组件调用链

| 组件 | 功能与接入 | 主要调用链及代码位置 | 已验证范围 |
| --- | --- | --- | --- |
| Harness / DeepAgent | 六角色执行与 Rail 装配 | `web/manager.py` → `harness/run_case.py` → `harness/team_spec.py` | 真实 SDK 构建与离线回归，未执行模型 |
| agent_teams | leader、成员、依赖任务和复核 | `team_spec.py` → `LeaderSpec/TeamMemberSpec`，任务来自 `skills/lr-chief` | 任务图、角色与生命周期回归 |
| AgentRail / RoleGuard | 每次模型与工具调用的权限、预算边界 | `harness/guard.py` 注册 `loanreview.role_guard` | 越权、凭据、模型工具裁剪回归 |
| ConfirmInterruptRail 扩展 | 人工确认与一次性消费 | `harness/confirmation.py` → `web/manager.py` → MCP 服务端确认校验 | 重放、篡改、快照变化、并发消费拒绝 |
| SkillUseRail | 角色方法注入 | `team_spec.py` 的 `core.skill_use` 与 `harness/roles.py` 内联回退 | 禁用文件系统时 SDK 问题已复现，保留回退 |
| 压缩后重注入 | 保持身份和边界约束 | `harness/inject.py` | 独立回归；开关受配置控制 |
| agent_evolving | 方法建议生成与审核 | `harness/evolution.py` → `ApprovalOnlyTeamRail` → `EvolutionReviewRuntime` | 仅审批型方法经验，真实生成未测 |
| SwarmFlow | 原生备选任务编排 | `harness/flow_runner.py` → `flows/loan_review.py`；Skill 包另含可复用 workflow | SDK MockBackend 两分支通过，不作模型成绩 |
| MCP | 25 个业务工具、每角色裁剪 | `harness/mcp_proc.py` → `mcp_server/agent_server.py` / `agent_service.py` | 真实本地 HTTP/stdio，跨 run 凭据拒绝 |

TaskCompletionRail 本轮评估与接入细节见 `docs/delivery/evaluation-20261209.md`。共享 token 账本覆盖成员及工具模型，不能仅用某个成员上下文的 token 数代替全案用量。

## 使用前后对照

| 项目 | 初赛基线 | 复赛本地实现 | 可用证据 |
| --- | --- | --- | --- |
| SDK | 0.1.19.post2 | 0.1.22，显式锁定依赖 | 升级报告和锁文件 |
| 主交互 | CLI / 旧接口 | 中文 Web、可信人审、持久 SSE 与回放 | Web 回归与浏览器验收 |
| 运行隔离 | 原运行入口 | 每 Web 运行独立库、凭据和 MCP 进程，并发 2 | 两个真实 MCP 进程回归 |
| 资产复用 | 仓库内方法和工具 | 独立生态包、输入输出示例和验证入口 | `ecosystem/VALIDATION.md` |
| 模型质量 / 人工节省 | 未测 | 未测 | 无前后性能分母，不提供提升百分比 |

## 资产清单

以下均位于 `ecosystem/assets/`。每项包含输入输出、README、许可和示例。最新本地验证详见 `ecosystem/README.md`、`VALIDATION.md` 及 `docs/delivery/ecosystem-20261209.md`。

| 类型 | 名称 | 功能、使用场景与复用价值 | Hub / 原生状态 |
| --- | --- | --- | --- |
| Swarm Skill | loan-disbursement-review | 六角色放款前审查 workflow，可复用业务任务编排 | 未发布；真实原生一案未验 |
| MCP 连接器 | loan-review-mcp | 角色裁剪的 25 工具协议、可信 host 预建 session | 未发布；实测六 stdio 共一 case/run，原生安装未验 |
| 专家团 | corporate-loan-review-team | 主审与五成员的身份、方法、固定角色连接器 | 未发布；六进程共享 run 接线通过，原生/模型未验 |
| Rail 插件 | strict-confirm-rail | 参数与资源绑定的一次性人审，可复用到高影响工具 | 未发布；独立假转账与真实 Rail 中断已测 |
| Skill | cn-amount-date-check | Decimal 金额与日期纯函数 | 未发布；脱离主仓库运行已测 |
| Skill | evidence-grounded-extraction | 引用受理、拒收与修正方法 | 未发布；本地字面引用校验已测 |
| Skill | credit-approval-conditions | 跨页、无编号、复合前提候选保全及引用校验 | 未发布；独立回归和 dev 实际 PDF 已测；非分类准确率/召回率 |
| 专家 | loan-document-clerk | persona、lr-doc-clerk Skill、固定角色连接器 | 未发布；真实本地角色权限通过；模型录入未验 |
| 专家 | payment-purpose-reviewer | persona、lr-payment Skill、固定角色连接器 | 未发布；真实本地角色权限通过；模型审查未验 |
| 通用连接器 | evidence-doc-reader | PDF/图片、稳定行号、页图、字面检索和引用校验 | 未发布；项目外独立五工具 stdio 与本机 OCR 通过 |

真实本地共享运行由 `shared_runtime.py prepare` 一次创建 case/run 和六份私有 grant。六个 `serve` 进程只连接已有运行，逐次校验角色、案件、run 和撤销状态。扩展探针实际验证一 run、六 grant、六角色工具裁剪、跨案拒绝、未确认 ASK 拒绝和撤销生效。专家与专家团配置使用同一 `LR_SESSION_DIR`，不让每个成员自行新开案件。默认共享入口不启用工具判定模型，且没有通用原生宿主的人审侧信道，敏感写操作继续拒绝；真实模型及定稿使用项目可信 Harness/Web。

这些验证不能代表 Agentic Hub 官方 CLI 校验或 JiuwenSwarm 市场安装。2026-12-09 只读检查所列应用目录、PATH 与配置目录存在性，未发现原生宿主或 agentichub CLI，未读取配置内容，未自动安装。提供的 `native_validate.py --execute` 仅在 CLI 已安装时执行本地 validate，绝不发布。实际状态保留 `not_installed` / `not_verified`。

本轮生态 21 项回归及 8 项角色资源回归通过，新增独立包 3 项 unittest 通过；P0 六探针与扩展四 profile 均实际执行。通用读取器整体复制到临时目录，通过 Python `-I` 启动，不依赖业务源码，返回两页原始行号与真实 MCP Image。英文扫描页使用本机 Tesseract 成功读取；中文 dev-001 扫描观察到识别误差，dev-002 数字批复用于条件方法的原文验证。所有结果保留来源与置信度，不声称中文识别准确率或条件召回率，模型调用为 0。

## 社区贡献

| 候选 | 当前材料 | 验证与状态 |
| --- | --- | --- |
| 禁用文件系统后的只读 Skill 加载 | `docs/community/issue-skill-readonly.md` 与补丁 0001 | 0.1.22 与固定 develop 复现；补丁为候选设计，未完整装配/未发布 |
| OTLP exporter 可选依赖 | `issue-optional-otlp.md` 与补丁 0002 | 干净环境前失败、候选后导入通过；生产保留显式依赖，未发布 |
| 成员按角色裁剪 MCP 工具 | 中文实践文档与 PR 正文 | 真实 callback 框架本地用例通过，未发布 |
| 严格一次性确认 | 独立 Rail 资产和复现说明 | 重放/篡改/跨会话拒绝测试通过；上游选项设计待维护者讨论 |

2026-12-07 固定上游 revision `585bc7bc02f9cae1fe8b3819106ec8ed2b76b106` 的候选与文档合跑 9 项通过。完整上游测试集未跑，不能宣称补丁已合入。实际 issue/PR 链接目前均为“未发布”。发布前需重新核对最新上游、重复记录、作者与 CLA，并由负责人批准具体正文。

## 调用与验证

从仓库根目录执行：

```bash
uv sync --frozen
PYTHONPATH=src:. uv run python ecosystem/validate.py
PYTHONPATH=src:. uv run python -m pytest tests/ecosystem tests/unit/test_role_assets.py -q
PYTHONPATH=src:. uv run python ecosystem/probes/run.py --out var/ecosystem/new-base.json
PYTHONPATH=src:. uv run python ecosystem/probes/extended.py --out var/ecosystem/new-extended
PYTHONPATH=src:. uv run python ecosystem/probes/native_validate.py --out var/ecosystem/new-native.json
```

输出路径必须未存在以保留历史。最后一条在本机因原生 CLI 未安装返回 exit 2，这是未验证状态，不是模型失败或安装通过。独立资产按各自 README 命令运行，不需要业务数据库的纯函数资产可复制到新目录验证。MCP 与专家团必须遵守受信任宿主的身份分配，不能把角色名参数当凭据。`validation.json` 的 `native_host_validated`、`real_model_validated` 和 `hub_published` 状态各自独立。

## 演进的实际路径

团队复核反馈进入 `AgentEvolutionBridge`，桥只在启用开关、真实 token 记录、任务完成和有效证据存在时请求审批型演进。候选只能改变允许的方法正文，排除身份、权限、规则与裁决。审核员通过 Web 查看、批准或驳回，激活后才可在后续运行按版本使用。

业务口径经 `decision_record(promote_to_policy=true)`、`policy_propose`、干跑与人工批准产生，与方法经验分库存储。退役和来源失效会阻止后续复用。现阶段不能宣称演进自动提高准确率，效果需 E1–E6 与消融报告支撑。
