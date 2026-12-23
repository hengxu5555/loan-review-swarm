# 本地源码运行与工具模型配置（2026-11-04）

当前交付方式是完整源码目录或源码 ZIP。运行依赖 Python 3.11、项目依赖以及目录中的 `agents/`、`skills/`、`flows/` 和字段规格。普通 wheel 只包含 Python 包，尚不支持脱离这些资源的完整运行；不要把安装 wheel 当作整套系统已经部署。

## 源码入口

在源码根目录准备项目 `.venv` 和依赖后，优先用 Makefile 目标，或显式源码启动器：

```bash
.venv/bin/python scripts/run_local.py -m loanreview.mcp_server --check
.venv/bin/python scripts/run_local.py -m scripts.check_skills
.venv/bin/python scripts/run_local.py -m loanreview.harness.run_case --check
```

也可以从其他目录用绝对路径调用 `python /源码根/scripts/run_local.py -m 模块名`。启动器固定子进程工作目录为源码根，前置 `src/` 和源码根到 `PYTHONPATH`；传入的相对路径都以源码根为准。它优先使用源码根已有的 `.venv`，不会安装依赖或修改用户全局配置。应用自身仍按其配置规则读取环境。

本机实际发现 editable 安装的 `.pth` 带 macOS hidden 属性，裸 `.venv/bin/python -m loanreview...` 不能可靠发现包。Makefile 已显式提供 `PYTHONPATH`；启动器不依赖 `.pth`，不需要反复更改系统文件属性。MCP 子进程也显式设置源码路径。

技能安装默认只预览，必须指定目的地；实际复制需要 `--apply`。不得把用户全局技能目录作为默认写入位置。目标或其祖先含符号链接时拒绝安装。

```bash
.venv/bin/python scripts/run_local.py -m scripts.install_skills --destination /明确的本地工作区
```

## 分开配置智能体与工具模型

| 用途 | 配置 | 是否会自动请求模型 |
|---|---|---|
| SDK 主模型、材料读取模型 | `LR_MODEL_MAIN__*`、`LR_MODEL_READER__*` | 配置检查不会请求；普通评测还要求 `--execute` |
| 工具内语义判定 | `LR_MODEL_JUDGE__*` | 普通本地运行还要求 `LR_TOOL_MODELS_ENABLED=true` |
| 扫描页 VLM 转写 | `LR_MODEL_VLM__*`、`OCR_BACKEND=vlm` | 同样要求工具模型开关和完整 VLM 别名 |
| 独立 MCP 服务 | `LLM_ENABLED=true` | 直接服务使用这一开关；普通评测不会据此自动打开工具模型 |
| 封存最终评测 | 完整四别名、`LLM_ENABLED=true`、冻结与一次性守卫 | 使用独立最终入口；本轮未运行真实封存评测 |

每个别名的字段是 `PROVIDER`、`API_BASE`、`API_KEY`、`MODEL`，通过双下划线设置，例如 `LR_MODEL_JUDGE__MODEL`。密钥只由用户在本地环境配置，不写进报告、示例命令或源码。配置完整表示具备请求条件，不代表模型能力或外部连通性已经通过验收。

普通 `evals.run`、`evals.run_agent`、`evals.evolution_agents` 和 `run_case --spawn-mcp` 默认 `LR_TOOL_MODELS_ENABLED=false`。即使环境中已有 `LLM_ENABLED=true`，也不会因此打开这些入口的工具模型。工具模型与主模型共用运行预算，配置为 `SWARM_TOKEN_BUDGET`；运行时限为 `SWARM_CASE_TIMEOUT_S`。开启工具模型也不会自动采用云 OCR：`OCR_BACKEND=none`、`tesseract`、`vlm` 必须明确选择。VLM 转写用于文本和证据位置，签章真伪不在本次已验证能力内。

通过代码集成 MCP 时使用：

```python
McpProcess(home, allowed_roots=roots, llm_enabled=True, service_settings=service)
```

`service.llm_enabled` 也必须为真。父仓库先调用 `effective_service_settings(service)`，统一 judge 别名与工具实际模型。管理器只投影模型、OCR、门槛和预算等白名单字段，状态目录、数据库及材料根目录仍由 `home`、`allowed_roots` 指定。显式配置子进程不从工作目录的 `.env` 补入另一份模型参数；环境不会写入日志。未提供显式配置时，管理器仍默认关闭模型。

## 普通开发评测

以下命令不带 `--execute`，只验证输入并生成“未运行/未配置”报告，不建立模型能力结论：

```bash
.venv/bin/python scripts/run_local.py -m evals.run --split dev --cases dev-001
.venv/bin/python scripts/run_local.py -m evals.run_agent --agent contract_reviewer
.venv/bin/python scripts/run_local.py -m evals.evolution_agents
```

配置完成后，用户可在相应命令中显式添加 `--execute`。模型尚未配置的当前阶段，不执行这些外部请求。离线验收脚本强制关闭模型，MockTransport 和 SDK 替身测试不计作真实模型评测。

场景的 `evaluation_context.json` 是显式业务背景，与答案文件分开。白名单只接受 `synthetic=true`、受托支付门槛、历史发票登记和严格布尔值 `allow_invoice_deferral`。文件不存在时采用无门槛、空历史、不可延期的保守背景，报告记录其哈希为 `null`。存在时报告逐案记录 `context_sha256`。

业务背景在注册案件后、运行开始前注入。历史案件编号保持原值；同发票号的相同案件和金额幂等，冲突拒绝。已开始过运行的案件不得再覆盖背景。单角色理想阶段预置也只从此背景取得门槛、延期许可和历史登记，不能借答案文件带入这些业务设置。封存入口只接受其守卫已经验证的原始背景对象，不通过普通开发加载器绕过封存检查。

## 失败证据与报告解释

发生执行、导出或子进程清理异常时，入口从本次结果文件、只读数据库及本次轨迹恢复可核实的运行编号、用量和状态。JSONL 最后一行截断不会丢弃前面的有效记录。共享库恢复排除启动前已有运行，不借用其他案件的耗用。

报告中有已观测模型调用的失败运行仍保留 `model_executed=true` 及已记录 token，状态为 `failed`；这不代表成功完成审核。启动即失败且没有模型观测时标记 `attempted_failed`，未知用量保持未知。演进序列前案失败后，后续未尝试案件标记 `not_run`，不能替换为零用量的成功运行。

本轮局部证据见 `tests/evals/test_entry_boundaries.py`、`tests/integration/test_tool_model_config.py`、`tests/integration/test_mcp_proc.py`、`tests/unit/test_source_launcher.py`。其中子进程测试验证真实配置传递和同库路径，模型请求只使用 `httpx.MockTransport`；未调用外部模型、未安装原生 WorkSwarm、未执行真实封存集。
