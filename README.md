# 放款审核蜂群

## 复赛评审入口

奔向AGI · 对公放款审核 · 本地 Web 体验

- [本机安装与启动](LOCAL_REPRODUCTION.md) · [容器方式和模型配置](docs/22-web-deployment.md) · [本地配置样例](deploy/.env.example)
- [演示案例 dev-001 的十份原件](data/v2/dev/dev-001/docs) · [本次六角色实测](docs/delivery/swarmflow-dev001-20261222.md) · [生态资产复核](ecosystem/HUB_CHECK.md)

本仓库包含 26 个合成案例和 283 份原件。首次启动可不配置模型，设置本地口令即可查看样例列表及模型状态。实时审核调用外部模型，按服务商规则计费。演示基准日为 2026-09-10，选择 SwarmFlow 固定编排。历史意见书保留草稿，尚有 10 项补件。重新启动的实例不会载入历史人工裁决。

## 介绍

对合成的对公贷款材料做可追溯审核。当前依据用户采纳的 [复赛执行方案](specs/80-final-demo/plan.md) 开发：**六个智能体角色、25 个 MCP 工具、20 个检查项**。角色读取原文并提交字段，工具核验引用和执行规则，审核员裁决待办，最终导出意见书。

本地工具闭环、六角色 Web 工作台、Docker 部署和生态审阅包已实现，已完成[百炼单据和单条规则联调](docs/delivery/real-model-20261222.md)。同日的[真实六角色整案记录](docs/delivery/swarmflow-dev001-20261222.md)覆盖一笔合成开发案，包含两次同案续跑和负责人逐项裁决。自主 Team 整案和外部平台仍待验收，分项状态见 [复赛任务](specs/80-final-demo/tasks.md)。真实模型指标以实际运行报告为准。2026-11-03 补齐新版合成集、独立角色评测、过程评分、共享用量预算、分页附件、可选 VLM 转写与待审方法演进。脚本模拟角色、人审与 MockBackend 的验证均单独标注，不代表真实模型准确率。架构查缺补漏见 [新版实施说明](docs/16-new-spec-alignment.md) 、[文档字段差异](docs/14-agent-document-gap-review.md) 和 [本地交付说明](docs/17-local-delivery.md)。

## 架构

```mermaid
flowchart LR
    D[PDF / 图片] --> M[稳定页码与原文行号]
    M --> A[六角色团队]
    A --> T[lr · 25 MCP 工具]
    T --> F[引用校验与事实库]
    F --> R[20 检查项与冻结口径]
    R --> H[待办与人工确认]
    H --> O[意见书与裁决历史]
    H --> P[口径草案与审批]
```

- `agents/roles/` 保存六角色身份；`skills/` 保存方法和唯一任务图。
- `src/loanreview/docs/`、`fields/` 处理原文、OCR、分类、字段引用及历史。
- `mcp_server/` 提供 `/mcp` 与 `/r/<role>/mcp`，每个运行发放独立角色凭据。
- `review/`、`rules/`、`policy/` 负责规则、失效重算、口径和结论链。
- `harness/` 为六角色 SDK 运行器；`flows/` 为 SwarmFlow 备选编排。
- `src/loanreview/web/` 与 `web/src/final/` 为六角色可信宿主和工作台；`api/`、`swarm/` 为历史兼容入口。

金额、日期和比较结果由代码判断。三项人审工具使用绑定原始参数和资源快照的一次性确认；模型自报“已批准”不起作用。补录、更正或口径快照变化后的旧结果不能用于定稿。

## 场景

本地可演示材料登记、原文读取、带引用录入、缺件/金额/主体/期限检查、人工复核、口径草案审批、报告导出。图片检测只判断签章区域可见性，不证明真伪；证据不足保留人工。

完整合成案件烟测使用六个脚本角色与明确标注的模拟审核员，真实调用全部 25 工具。它会故意尝试伪造字段、越权和无确认写入，并验证这些尝试被拒绝；其最终意见不作为真实业务裁决。

## 依赖

Python 3.11、uv、openJiuwen、FastMCP 3、Pydantic 2、SQLModel 与 PDF/图像依赖，实际版本锁在 `uv.lock`。openJiuwen 已锁定 0.1.22，升级差异和实测探针见升级报告。本地 OCR 需要 Tesseract 与中文字库，见 [OCR 说明](src/loanreview/extraction/README.md)。Web 工作台需要 Node 20.19+ 或 22.12+。

全部材料为程序合成；只使用 dev/evolution，封存 test 不参与本轮开发或生成。第三方依赖见 [THIRD_PARTY.md](THIRD_PARTY.md)，许可为 Apache-2.0。真实银行连接、实际放款及参赛发布均未执行。

## 复赛 Web 快速启动

入口为 `src/loanreview/web/` + `web/src/final/`，使用 `/api/v2`。先在本地配置访问口令；主模型与读取模型未配时，页面明确提示并禁用开始审核。

```bash
mkdir -p .local
cp deploy/.env.example .local/demo.env
chmod 600 .local/demo.env
# 在本地文件中填写访问口令与已获准使用的模型配置。
./deploy/up.sh
```

打开 `http://127.0.0.1:8000`。Docker 构建会在隔离阶段生成 dev/evolution 样例，不依赖宿主 Python/Node 或数据；完整步骤、可选中文 OCR、HTTPS 与会话恢复见 [Web 部署手册](docs/22-web-deployment.md)。采用 Docker 前无需把密钥发到聊天。真实模型评测、公开部署和原生宿主验证分别验收。

SDK 已锁定 `0.1.22`，升级修复与真实探针结果见 [升级记录](docs/20-openjiuwen-upgrade.md)。第一批交付证据见 [2026-12-07 开发记录](docs/delivery/semifinal-20261207.md)，本轮最终代码、材料与验收边界见 [2026-12-09 本地交付记录](docs/delivery/semifinal-20261209.md)。

本轮四份复赛说明文档与内容核对见 [复赛材料](docs/semifinal/README.md)。真实模型批次计划和授权执行入口见 [模型选择与评测准备](docs/21-model-selection.md)，生态资产与共享运行接线见 [生态包](ecosystem/README.md)。脚本演示、自动化会话与真实模型/真人验收分别记录。

## CLI 与本地工具启动

```bash
cd loan-review-swarm  # 进入已下载或克隆的仓库根目录
uv sync
# 本仓库已附带新版演示原件。离线评分请按 LOCAL_REPRODUCTION.md 在独立副本中生成夹具。
make check-skill
make mcp-check      # 不调用模型；缺少模型配置单独显示
make mcp            # 仅监听 127.0.0.1:8765
```

`LR_HOME` 默认是仓库 `var/lr`，保存新协议状态、审计和报告，与旧工作台数据库隔离。`LR_ALLOWED_ROOTS` 默认仅允许新版与旧版的 dev/evolution；审核基准日必须由材料元数据或明确参数给出。无需为了本地烟测配置密钥。新版有 26 笔、283 份 PDF、307 页，其中 57 页为扫描件，11 类单据均有两套版式；生成说明与复现证据见 [v2 数据说明](datagen/README-v2.md)。

WorkSwarm 安装与配置见 [对接说明](deploy/workswarm/README.md)。`make install-skills` 默认只预览；显式指定工作区并加 `--apply` 才复制七个包。**WorkSwarm 桌面端和其人工确认侧信道尚未实机联调**。通用 stdio 无可信确认桥时拒绝三项人审操作，不会退化为相信模型参数。

## 快速上手

不需要模型的完整闭环：

```bash
make smoke-agent                    # 独立临时库；输出 result.json 与报告路径
make test                           # Ruff、严格类型和本地回归
make check-skill
make eval-rules                      # v2 理想事实下的规则评测，独立隔离库
make eval-rules-legacy               # 旧版 dev 基线回归
make trace                          # 需求到测试的索引，不等于完成率
```

需要保留烟测结果在指定目录时：`make smoke-agent OUT=var/agent-smoke-new`，目录不能已有烟测数据库。

一次保留全部离线证据：`make acceptance OUT=var/acceptance-new`，输出目录必须不存在。该命令关闭外部模型，运行静态检查、全量测试、数据哈希校验、真实 25 工具烟测与旧版规则回归；它不代表真实模型质量验收。新版规则评测将未观测指标保留为 `null`，本地保守语义判断仍可能需要人审，不能将其与人审后的真值混为同一阶段。

之后接入真实模型：把 `.env.example` 复制为 `.env`，填写 `LR_MODEL_MAIN__*`、`LR_MODEL_READER__*`，工具内判定器用 `LR_MODEL_JUDGE__*`；SDK 自动启动服务时显式开启 `LR_TOOL_MODELS_ENABLED=true`，独立 MCP 服务使用 `LLM_ENABLED=true`。不要把密钥发到聊天、提交到仓库或写入轨迹。

配置完成后执行 `make run CASE=data/v2/dev/dev-001`：自动启动本次 MCP 服务、进入终端人工交互、退出时回收本次进程。占用端口会自动换用空闲端口，并核对就绪服务的进程身份。它沿用 `LR_HOME` 和 `LR_ALLOWED_ROOTS`；日志在 `var/agent_runs/mcp.log`，本次轨迹和 `result.json` 在运行编号子目录。已有同库服务时，可直接运行 `uv run python -m loanreview.harness.run_case --case-dir data/v2/dev/dev-001`。缺少模型配置时明确退出，不启动子进程、不创建案件、不生成模型成绩。

模型评测入口：`make eval CASES=dev-001,dev-002 REPEAT=2 EXECUTE=1`；单角色用 `make eval-agent AGENT=payment_reviewer EXECUTE=1`；工具选择用 `make eval-tool-choice EXECUTE=1`。省略 `EXECUTE=1` 时只产生未执行报告，返回非零码。报告记录数据种子、角色/Skill 哈希、版本和观测来源，基线需使用 `make accept-baseline REPORT=... REVIEWER=... SHA256=...` 明确接受。

可选视觉转写要同时设置 `OCR_BACKEND=vlm`、完整 `LR_MODEL_VLM__*` 及相应工具模型开关（SDK 使用 `LR_TOOL_MODELS_ENABLED=true`，独立服务使用 `LLM_ENABLED=true`）；缺用量、超预算、运行切换均停止，不把失败转为空白成功。方法演进由 `LR_SKILL_EVOLUTION_ENABLED=true` 开启，只产出待审草案；审批命令见 `make experience ARGS="--help"`。`LR_COMPRESSION_AFTER_ITERATION` 仅用于评测历史丢失后的状态恢复，默认关闭。

最终评测入口已连接：`make eval-final` 默认只报告未运行；日期、显式确认、四模型配置、源码冻结及一次性标记全部满足后才可执行。当前仍未打开封存集，细节见 [最终评测说明](docs/18-final-evaluation.md)。

本地完整回放：`.venv/bin/python scripts/run_local.py -m evals.scripted_v2_review --truth-mode --split dev`，或将 split 改为 `evolution`。此模式明确使用理想字段、独立数字视图和模拟审核员；11 月 4 日 dev 为 20/20、evolution 为 6/6 最终结论匹配，但 E6 仍有 1 项初始人工待办，演进门槛返回非零。原 L1 指标保留，不把这次回放计作模型、抽取或 OCR 成绩。

当前分发完整源码 ZIP；本机 editable 导入异常时使用 `scripts/run_local.py -m 模块`。模型配置、业务背景与异常记录说明见 [本地运行说明](docs/19-runtime-configuration.md)。

旧调试工作台仍可用 `make demo` 启动，访问 [本地工作台](http://127.0.0.1:5173)。该界面展示的是上一版流程，新版以本页“复赛 Web 快速启动”的 `/api/v2` 工作台为准。


## 复赛工程检查

本机凭据文件与私有词表由负责人配置。`.gitignore` 排除 `.env`、本地词表、运行目录、数据集和生成报告。已跟踪文件不因忽略规则自动移出索引；初赛暂存基线在确认作者前保持完整。

```bash
.venv/bin/python scripts/check_secrets.py --tracked  # 已跟踪源码的离线检测
.venv/bin/python scripts/check_forbidden.py --terms "$LR_FORBIDDEN_TERMS"  # 发布前检查暂存区
```

`check_secrets.py` 默认检测暂存字节，`--tracked` 用于 CI，输出位置和检测类型。`.secrets.baseline` 只登记已逐条核实的合成测试值与公开摘要，匹配文件、检测类型、值哈希与整行哈希；新增或改值仍会拦截，报告单列已审误报数。`check_forbidden.py` 的词表默认位于负责人本机 `~/.config/loanreview/forbidden_terms.txt`，也可显式指定。词表缺失或为空返回 `not_verified`，该项留待负责人补齐。扫描范围只覆盖 UTF-8 源码，二进制列为未扫描，演示画面需单独复核。

CI 运行离线验收并关闭所有模型开关，生成数据仅含 dev/evolution。远程 CI、真实模型联调、原生宿主及部署实测分别记录。首个提交与后续外部发布均按负责人确认执行，当前未确认信息见复赛任务清单。
