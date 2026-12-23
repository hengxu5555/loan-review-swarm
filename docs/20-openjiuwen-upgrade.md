# openJiuwen 0.1.22 升级与边界复现

核验日期：2026-12-07。对应复赛方案 FIN-T10、FIN-T11、FIN-T12。

## 版本与环境

官方 [PyPI 发布元数据](https://pypi.org/pypi/openjiuwen/0.1.22/json) 确认最新非预发布、未撤回版本为 **0.1.22**，wheel 发布于 2026-12-04 10:58:29 UTC。`pyproject.toml` 已从 `0.1.19.post2` 升为精确固定 `0.1.22`，`uv.lock` 已重新解析。wheel SHA256：

```text
57ae5b77fae757d1ef7091a6e0dccc460a265bdfc457bc8320a3ee0f7b9ec9ea
```

本次在 macOS、Python 3.11.15、独立环境 `var/upgrade-20261207/.venv` 验证。共享 `.venv` 未升级。安装依赖访问了官方包仓库；业务检查、SDK 构建、工具通信和复现探针均未调用外部模型。测试通过不表示模型业务质量通过，JiuwenSwarm 原生宿主仍须独立验证。

```bash
uv venv --python 3.11 var/upgrade-20261207/.venv
UV_PROJECT_ENVIRONMENT=var/upgrade-20261207/.venv uv sync --frozen
LLM_ENABLED=false LR_TOOL_MODELS_ENABLED=false \
  UV_PROJECT_ENVIRONMENT=var/upgrade-20261207/.venv make test
LLM_ENABLED=false LR_TOOL_MODELS_ENABLED=false \
  UV_PROJECT_ENVIRONMENT=var/upgrade-20261207/.venv \
  make smoke-agent OUT=var/upgrade-20261207/smoke
LLM_ENABLED=false LR_TOOL_MODELS_ENABLED=false \
  UV_PROJECT_ENVIRONMENT=var/upgrade-20261207/.venv make mcp-check
```

## FIN-T10：实际 API 差异与修复

依据已安装 wheel 源码及真实 SDK 对象进行核验，没有依据 develop 分支推断发布版行为。`LeaderSpec`、`TeamMemberSpec`、`TeamAgentSpec`、`DeepAgentSpec`、`RailSpec`、`register_rail_provider`、`ConfirmInterruptRail`、`TeamSkillEvolutionRail` 和 `run_workflow` 的现用导入路径仍可用。

| 边界 | 0.1.22 的实际行为 | 项目处理及回归 |
| --- | --- | --- |
| MCP 鉴权回调 | `StreamableHttpClient._extract_auth_provider` 倒序选择成功 provider；默认空 header provider 覆盖原先先执行的角色 provider | 本项目可信鉴权 callback priority 从 `1000` 改为 `-1000`，使其在 SDK 默认 callback 后执行；角色工具守卫的高优先级不变。新旧两条编排路径均修复，六角色真实 MCP 测试保留越案拒绝、动态撤销与独立 bearer。 |
| 人工中断身份 | 中断新增独立 `interrupt_id`；`InteractiveInput.update(tool_call_id, …)` 是按工具调用匹配最近中断的兼容接口 | `Interaction` 增加可选 `interrupt_id`，优先保留真实中断 ID，并调用 `InteractiveInput.answer` 精确回复；旧无此字段事件仍走兼容路径。团队、单角色、Flow 共用转换。测试证明上一中断的回答不能匹配同一 tool call 上的下一中断。 |
| 记住审批 | 新确认载荷支持 `persist_allow` 等持久允许信息 | 严格确认 Rail 继续忽略记住许可及自动批准提示，每次 ASK 独立确认。测试覆盖 `persist_allow=True/False/None`、重复回答、后续调用；一次性 nonce、参数哈希、资源快照和服务端身份校验不放宽。 |
| 图片能力探测 | `DeepAgentSpec.enable_read_image_multimodal=None` 可在初始化时触发模型能力探测 | 所有角色与旧版 Swarm 显式置 `False`；实际图片识别仍由受控文档工具执行。避免新增模型请求绕开本项目用量记录。 |
| 流探针 | SDK `TeamAgent.stream` 现调用 `_prepare_initial_input`、`_consume_stream_queue` | 离线协调替身绑定这两个真实 SDK helper；仍由真实 SDK stream/idle/close 控制器验证，不把替身当真实模型完成。 |
| 原始 MCP client 异常 | transport 失败不再保证返回失败 `ToolOutput`；撤销 token 后的 HTTP 401 在无调用 deadline 的原始 client 中可能持续等待 | 原始 client 回归显式使用 `timeout=0.5` 并断言超时。正常 agent 工具调用经过 SDK AbilityManager 的 deadline，本项目另有最长 900 秒案件限制；撤销后服务端始终拒绝写入。此 SDK 行为保留为已知限制，没有声称已在 SDK 修复。 |
| MCP 子进程解释器 | 本项目原有管理器固定使用仓库共享 `.venv/bin/python`，隔离环境的父进程可能启动旧 SDK 环境的子进程 | 改用 `sys.executable`，保留虚拟环境 symlink，不做 `resolve()`，不根据环境变量选择另一个解释器；当前解释器失效即拒绝。新增三项回归先全部失败再修复；真实启动测试同时断言子进程命令路径。 |

先跑旧针对性测试得到 **115 通过、4 失败**，失败包括鉴权 provider 被覆盖和流探针 helper 变化；再增加图片探测、真实 provider 选择与精确中断 ID 的失败用例后修复。新的针对性集合 **14 项通过**。完整检查另发现旧 FakeTeam 构造了空 `interrupt_id`，修正替身为真实 SDK 事件形状，并给等待人工队列添加测试 deadline；对应生命周期 **11 项通过**。完整回归和两项命令结果见下方验收记录。

## FIN-T11：关闭文件系统时加载 Skill

复现入口使用真实 `SkillUseRail` 和 `SkillTool`，建立仅含一个合成 `SKILL.md` 的临时目录，关闭系统操作，禁止网络。它不读取业务材料、密钥或封存集。

```bash
var/upgrade-20261207/.venv/bin/python tests/harness/sdk_upgrade_probe.py skill
```

观察结果：

```json
{
  "sdk_version": "0.1.22",
  "network_allowed": false,
  "model_calls": 0,
  "result": {
    "discovered": ["probe-skill"],
    "filesystem_enabled": false,
    "load_success": false,
    "error": "'NoneType' object has no attribute 'fs'"
  }
}
```

`harness/tools/skills/skill_tool.py` 仍通过 `self.operation.fs().read_file(...)` 读取文件。发现 Skill 成功不等于加载成功；探针退出 0 表示已记录观察结果，应查看 `load_success`。本项目继续由宿主读取本人批准的 Skill 并内联进角色 prompt，不向模型开放文件系统、Shell 或任意 Skill 路径，也不改回无法工作的原生加载。此项可作为 WS6 上游问题候选；本轮未提交 issue 或 PR。

## FIN-T12：无 OTLP exporter 的干净环境

先创建全新隔离环境，仅安装基础 SDK，且在装项目依赖前运行探针。为复现保留一份独立目录，避免对正常开发环境卸载依赖：

```bash
uv venv --python 3.11 var/upgrade-otlp-repro/.venv
uv pip install --python var/upgrade-otlp-repro/.venv/bin/python openjiuwen==0.1.22
var/upgrade-otlp-repro/.venv/bin/python tests/harness/sdk_upgrade_probe.py build
```

原始观察中三个 distribution：`opentelemetry-exporter-otlp`、`opentelemetry-exporter-otlp-proto-http`、`opentelemetry-exporter-otlp-proto-grpc` 均不存在。尚未调用模型或构建团队即出现 `ModuleNotFoundError: No module named 'opentelemetry.exporter'`。主要导入链：

```text
openjiuwen.agent_teams
→ harness.rails.evolution
→ agent_evolving.trajectory.processor
→ extensions.observability.otlp_codec
→ opentelemetry.exporter.otlp.proto.common._internal.trace_encoder
```

项目保留显式 `opentelemetry-exporter-otlp>=1.25`，本次锁文件解析为 `1.45.1`。补齐项目锁定依赖后，相同真实 SDK 双成员团队构建通过：`built=true`、`filesystem_enabled=false`、`network_allowed=false`、`model_calls=0`。安装 exporter 不表示启用遥测发送；复现探针直接禁止 socket 网络。团队演进、在线训练等可选组件的 warning 不能用来推断模型能力已验证。此项同样列为 WS6 候选，未对外发布。

## 验收记录与证据

原始本地证据位于 `var/upgrade-20261207/`，不应把整个环境目录或 DEBUG 日志纳入对外源码包：

| 文件 | 内容 |
| --- | --- |
| `pypi-release.json` | 公开发布元数据与 wheel/sdist 哈希 |
| `before-fix-tests.log` | 原针对性集合的 4 项失败 |
| `new-regression-before-fix.log` | 新图片探测默认值回归在修复前失败 |
| `auth-regression-before-fix.log` | 真实 SDK provider 选择回归在修复前失败 |
| `interrupt-regression-before-fix.log` | 精确中断回复回归在修复前失败 |
| `targeted-after-fix.log` | 修复后 14 项针对性测试 |
| `skill.log` | FIN-T11 真实负结果 |
| `no-otlp-build.log` | FIN-T12 未安装 exporter 时的原始异常链 |
| `with-otlp-build.log` | 补依赖后的真实 SDK 构建结果 |
| `make-test.log` | 最终 lint、类型与完整 pytest 结果 |
| `smoke-agent.log` | 六角色、25 工具脚本业务冒烟；模拟审核员，真实服务/数据库/报告 |
| `mcp-check.log` | 六角色与 25 工具契约检查，无模型请求 |
| `interpreter-before-fix.log`、`interpreter-after-fix.log` | 解释器选择修复前 3 项失败，修复后与真实 MCP 进程测试合计 6 项通过 |
| `upgrade-regressions-final.log` | 7 项升级回归，含两个并发运行各自六角色 provider 选择、关闭一个运行不影响另一个 |
| `smoke-agent-current-interpreter.log`、`mcp-check-current-interpreter.log` | 解释器修复后的两项命令重跑 |

2026-12-07 升级工作快照的实际结果：

| 命令 | 结果 | 验证范围 |
| --- | --- | --- |
| `make test` | 退出 0；Ruff 通过；24 个核心文件 mypy 通过；**719 passed、5 warnings，102.87 秒** | 既有 680 项测试及本轮已加载的新测试。5 个 warning 来自 SDK 的 Pydantic/SQLAlchemy 弃用用法。 |
| `make smoke-agent` | 退出 0；六角色、25 工具；`model_calls=0`；报告 `decided / approve_after_docs` | 显式合成角色和审核员，真实服务、数据库、报告。11 份材料、90 个字段。 |
| `make mcp-check` | 退出 0；`tool_contracts_25=true`、`role_cards_6=true` | 本地契约与目录配置，模型请求关闭。 |
| `uv lock --check` | 退出 0 | 项目依赖声明与锁文件一致。 |

集成复核发现：上述首次 719 项中，`McpProcess` 的真实子进程测试实际使用共享 `0.1.19.post2` 环境，父 pytest、直接 SDK 对象测试、`make smoke-agent` 和 `make mcp-check` 使用 `0.1.22`。业务冒烟直接调用 `AgentReviewService`，没有启动 `McpProcess`。不能把首次 719 项称为全链路统一 SDK 版本验证。解释器修复后，新增测试实际启动选定解释器读取 SDK distribution 版本，并在真实 MCP 服务启动时核对命令路径；对应 6 项通过。

Web 工作流仍有同事进行最终收尾，整轮交付须在所有文件冻结后再统一运行验收；上述 719 项对应本次执行时收集的代码快照，不替代后续冻结验收。原初赛 680 项是当时本地测试数；新增测试后的总数不代表模型准确率或真实宿主验证。业务冒烟完成的人工裁决来自显式合成审核员，不是自动放行能力。
