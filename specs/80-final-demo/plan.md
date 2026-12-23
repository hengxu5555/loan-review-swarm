# 复赛 DEMO 执行方案｜放款审核蜂群（奔向AGI）

> 用户于 2026-12-07 采纳此方案作为复赛开发范围。以下忠实保留所提供文档的完整抽取文本，仅增加 Markdown 标题、段落与表格分隔。原文的仓库内优先级约定不改变系统或开发者指令。日期、版本、成绩与对外行动均是原文所述基准或计划，执行状态见 tasks.md。
> 来源文件：复赛 DEMO 执行方案｜放款审核蜂群（奔向AGI）.docx。图示在抽取文本中只有标题和说明，本文不补造图中信息。
> 完整抽取文本 SHA-256：`ec745c1a6aa579e7b6be0efe18707d18004587d4821520a2cda311093705be42`。

Dec 7, 2026 · @hengxu

## 一页结论

结论：可以用 harness，而且应该用——用 openJiuwen 自己的 Harness（openjiuwen.harness，即 DeepAgent + Rails），不用 Claude Agent SDK、LangChain Deep Agents 这类外部 harness。

为什么是它：复赛 100 分里有 40 分看 openJiuwen 生态（使用 20 + 贡献 20），而且要求生态组件“在核心业务链路中发挥实际作用”。openJiuwen Harness 就是官方的通用 Agent 运行框架，初赛代码已经在用它（DeepAgentSpec、RailSpec、ConfirmInterruptRail，挂在 agent_teams 下面）。

怎么用：Harness 做每个角色的运行内核；agent_teams 做六角色协作层；JiuwenSwarm（现名 WorkSwarm）做资产兼容宿主；Agentic Hub 做资产分发。

外部 harness 不进产品链路：openJiuwen 虽然能把 Claude Code、Codex 挂成团队成员（harness_providers），但会削弱“openJiuwen 原生”的使用深度，国内调用也有网络与合规问题。它们只当你的编码助手。

复赛最大的 6 个缺口（按扣分风险排序）：

从未接真实模型。初赛闭环全部是脚本角色 + 模拟审核员，而复赛明确“不能仅通过预设结果或 Mock 数据展示”。

没有给评委用的界面。新版主线只有终端交互，旧 Web 工作台还是上一版五角色流程。

生态贡献为零。没有 Hub 资产、没有 issue/PR；团队包写的是 kind: team-skill，按 Hub 命令行的规则会被当成普通 Skill。

没有 Git 仓库和提交历史，而规则要求源码放个人 GitHub/AtomGit 仓库。

没有 Docker、一键部署、在线地址，也没验证过 30 分钟多人轮流使用。

视频、PPT、四份说明文档都还没做。

节奏：今天 12-07（周一）到 12-27（周日）截止，共 20 天。12-18 前所有 Hub 资产提交审核、PR 提交；12-19 冻结代码；12-26 提交材料，留 1 天余量。

两个演示主场景：

场景 A，一笔放款材料的协作审核：真实模型驱动六个角色读单据、带原文行号录字段、跑 20 项检查，审核员在 Web 上裁决，出具可追溯的意见书。

场景 B，经验沉淀与复用：一项裁决生成口径草案，预览对历史案件的影响，人批准后生效，下一笔同类案件的人工待办减少。

## 给执行 AI 的说明

本方案是复赛阶段的最高优先级任务书；与仓库 AGENTS.md、specs/constitution.md 冲突时，以本节为准。

开工前三步：

把本方案导出为 Markdown，存为仓库 specs/80-final-demo/plan.md。

按 specs 现有格式拆出同目录下的 requirements.md、design.md、tasks.md，任务编号沿用本方案的 FIN-Txx。

更新 AGENTS.md：当前基准改为本方案；把“openJiuwen 固定 0.1.19.post2，禁止升级”改为“按 FIN-T10 升级，时间盒 1.5 天”；在 constitution 第四条技术栈表加入 Web 工作台与 Docker。

继续有效的初赛约束（不放松）：

原文先行：字段只能经 fields_submit 的引用校验进入规则，不从文件名、答案或模型结论取值。

规则判断、人做裁决：模型不能产出“通过”；裁决、口径生效、定稿三个工具只认一次性确认。

角色凭据绑定案件、运行和角色；actor 参数不是身份凭据。

只用合成的 dev 和 evolution 数据；封存 test 只在 WS8 的一次性最终评测中使用。

密钥只放本机 .env 或云主机环境变量，不进仓库、日志、截图、视频。

复赛新增红线：

不伪造任何运行效果、调用记录、指标或生态贡献证明。每个数字都来自可复现的运行报告，并写明模型、日期、样本数。

真实模型运行与回放、模拟在界面、文档、视频中明确区分标注。

仓库和提交材料中不出现任何公司名、银行名、内部系统名、需求编号。每次 push 前跑 scripts/check_forbidden.py，词表由人提供，放本机，不入库。

对外动作先出草稿，经人确认再执行：公开仓库、push、发布 Hub 资产、提 issue/PR、给主办方发消息。

只提真实、可复现的 issue/PR。先在最新版复现，复现不了就放弃，不凑数。

执行节奏：

每个任务先写测试或评测用例；改完跑任务列出的验证命令，通过才勾选，并追加一行“完成：日期 + commit”。

遇到 spec 不清或需要人拍板：在 tasks.md 写“待确认：…”，转去做不依赖它的任务，不停工等待。

每天结束输出日报：完成、阻塞、明日计划、待人确认事项。

标记约定：标【人】的任务只有人能做（账号、密钥、付费、对外沟通、配音、拍板），AI 只准备材料和清单。P0 必须完成，P1 尽量完成，P2 有余力再做。

## 复赛要求拆解

决赛 100 分里 60 分看作品本身、40 分看 openJiuwen 生态；评审结合 DEMO 体验、源码、文档、生态资产和现场答辩综合打分。

| 评分维度 | 分值 | 评委看什么 | 本作品的拿分点 | 证据放哪 |
| --- | --- | --- | --- | --- |
| Agent 创新与应用价值 | 30 | 场景真实性、创新程度、实际效果、用户体验 | 放款前跨材料交叉核验；“原文证据、规则判定、人做裁决”分权；口径与经验沉淀；真实模型跑出的检出与人工待办数据；Web 一键体验 | 在线体验、视频、PPT、评测报告 |
| Agent 技术与系统设计 | 30 | 架构、任务规划、多 Agent 协作、工具、上下文与记忆、可靠性、工程质量 | 六任务依赖图 + verifier/challenger 复核 + 补录回路；25 个 MCP 工具按角色裁剪；一次性人审确认；事实变化触发检查失效；预算、超时、SwarmFlow 降级；评测体系 | architecture.md、technical_solution.md、源码与测试 |
| openJiuwen 生态使用 | 20 | agent-core、JiuwenSwarm 等的使用深度，是否在核心链路发挥作用 | Harness（DeepAgent + Rails）、agent_teams、agent_evolving、SwarmFlow 都在主链路；同一套资产能在 JiuwenSwarm 中运行；给出使用前后对比数据 | ecosystem_report.md 的组件映射表与调用链路 |
| openJiuwen 生态贡献 | 20 | 资产的原创性、质量、复用价值；bug fix/feature 的 issue 与 PR | SwarmSkill、专家团、连接器、Rail 插件、通用 Skill、专家；2–4 个真实 issue/PR | Hub 链接、AtomGit 链接、ecosystem_report.md |

评审说明里有三条直接影响策略：贡献“不以数量简单决定得分”；“仅提交文档、未形成实际可用能力的贡献不应获得较高评价”；生态使用看是否“真正融入核心业务链路”，不看架构图。

硬性要求核对清单（提交前逐项打勾）：

☐ 基于初赛创意（放款审核蜂群），核心方向不偏离

☐ 核心功能闭环，不靠静态页面、预设结果或 Mock 数据

☐ 至少 1–2 个核心场景端到端：用户输入 → 理解与规划 → 执行 → 输出

☐ 可独立运行，提供可访问的 Web 界面或可交互 CLI

☐ 暂未实现的非核心功能，标注功能边界和已知限制

☐ 标准环境独立运行，提供完整依赖和启动说明；建议 Docker 镜像或一键部署脚本

☐ 核心功能稳定运行至少 30 分钟，支持多位评委轮流体验

☐ 清晰的用户引导和预设示例输入

☐ 异常输入与执行失败有容错，系统不直接崩溃

☐ 提供示例数据、获取方式和访问说明

☐ 源码放个人 GitHub/AtomGit 仓库（作品包不直接放代码），含配置文件与 README

☐ 在线体验地址（建议）；没有则提供本地部署方案

☐ 视频：MP4，1080P 及以上，5 分钟以内，不超过 500MB，至少一个完整核心流程，含语音解说或字幕

☐ 答辩 PPT：PPTX，10–25 页，覆盖通知列出的 8 项建议内容

☐ 技术方案说明 + README 部署说明

☐ 《生态使用与贡献说明》，含 Hub 发布链接与 issue/PR 链接

☐ 目录结构按官方样例，压缩包命名 DEMO-团队名称-作品名称.zip

☐ 第三方开源组件标注来源和许可证

☐ 只使用合成或脱敏数据

☐ 源码、视频、生态材料与实际作品一致

## 初赛作品现状盘点

初赛底子很厚：六个角色、25 个 MCP 工具、20 项检查、Skill 包和 680 项本地测试都已就绪；缺的是真实模型、给评委用的形态，以及生态动作。以下以 2026-11-04 版源码为准。

已有、可直接复用：

| 模块 | 现状 | 位置 |
| --- | --- | --- |
| 六个角色 | 主审、单据录入员、条件解析员、材料完整性审查员、合同审查员、用途与支付审查员；角色卡是身份和工具权限的唯一来源 | agents/roles/ |
| MCP 工具 | 服务名 lr，25 个工具；HTTP 角色端点 /r/<role>/mcp 加 stdio；统一报错，单次返回不超过 6000 字符 | src/loanreview/mcp_server/ |
| 检查与口径 | 20 项检查（15 项确定性、4 项语义、1 项图像）；口径草案、干跑、生效、退役；意见书渲染 | review/、rules/、policy/、report/ |
| openJiuwen 集成 | agent_teams 组队；DeepAgentSpec；自定义 Rail（角色工具守卫、严格确认中断）；Skill 演进 Rail；SwarmFlow 备选编排 | harness/、flows/ |
| Skill 包 | 1 个团队包 + 6 个角色 Skill；另有一个重复的条件解析 Skill（lr-condition 与 lr-conditions） | skills/ |
| 合成数据 | 26 笔（dev 20 + evolution 6）、283 份 PDF、307 页，其中 57 页扫描件，11 类单据各两套版式；另有封存 test 与一次性最终评测入口，日期守卫为 2026-12-19 | datagen/、docs/18-final-evaluation.md |
| 评测 | 结果、证据、轨迹、人审、说明质量等评分器；离线验收 13 步 | evals/、scripts/offline_acceptance.py |
| 旧 Web 工作台 | React + FastAPI，前端约 3700 行，展示的是上一版五角色流程 | web/、src/loanreview/api/ |

对照复赛要求的缺口：

| 缺口 | 影响 | 处理 |
| --- | --- | --- |
| 真实模型从未联调（README 原话：真实模型与原生 WorkSwarm 宿主仍待联调） | 触碰“不能仅靠 Mock”；没有效果数据 | WS2 |
| 新版主线只有终端交互，Web 还是旧流程 | 评委难以快速上手 | WS3 |
| 没有 Git 元数据；部署说明里写着本机绝对路径 | 不满足仓库要求，原创过程难以佐证 | WS0 |
| openJiuwen 固定在 0.1.19.post2，PyPI 最新为 0.1.22 | 影响生态使用深度；issue/PR 要基于最新版 | WS1 |
| 团队包写成 kind: team-skill；条件解析 Skill 重复 | 上 Hub 会被识别成普通 Skill | WS5 |
| 没有 Docker、在线地址、稳定性验证 | 不满足运行与体验要求 | WS4 |
| 没有 Hub 资产，也没有 issue/PR | 生态贡献 20 分落空 | WS5、WS6 |
| 规则直跑的结论准确率 dev 75%、evolution 0%（人审前保守结果对照最终真值）；E6 零人工目标未达 | 效果说服力不足 | WS2 调优，结果如实披露 |
| JiuwenSwarm 原生宿主未实机联调 | 影响生态使用得分 | WS5 兼容验证，不作评委主入口 |
| 视频、PPT、四份文档未做 | 提交材料缺项 | WS7 |

## 关键技术决策

七个决策一次定下，执行中不再反复；每个都带降级方案。

### D1 Agent 框架：openJiuwen Harness + agent_teams

Harness 是 openJiuwen 官方的通用 Agent 运行框架。DeepAgent 内核负责任务循环、停止条件、ReAct 和子代理；Rail 在模型调用、工具调用前后注入能力。

本作品的映射：每个角色是一个 DeepAgent；六角色组队、任务板、复核由 agent_teams 提供；角色守卫、人审中断、Skill 加载、停止条件、轨迹与演进都用 Rail 实现。

复赛要做的是“用满并讲清”：每个 Rail 在代码里真实生效，并在 ecosystem_report.md 写清代码位置和作用。

刻意不开放文件系统与 Shell 工具（不挂 SysOperationRail）。银行场景最小权限，这本身是设计亮点，要在 PPT 里讲。

Claude Agent SDK、LangChain Deep Agents、Codex 等外部 harness 不进产品链路。

### D2 openJiuwen 版本：升级到 PyPI 最新稳定版（今天是 0.1.22），时间盒 1.5 天

已核对：初赛用到的主要符号在最新 develop 分支仍存在（LeaderSpec、TeamMemberSpec、DeepAgentSpec、RailSpec、register_rail_provider、ConfirmInterruptRail、TeamSkillEvolutionRail、MockBackend、run_workflow、TrajectorySpanProcessor）；部分定义换了文件，签名要实测。

做法：分支 chore/upgrade-openjiuwen，改 pyproject.toml 并重新锁定，修到 make test、make smoke-agent、make mcp-check 全绿；差异记入 docs/20-openjiuwen-upgrade.md。

降级：1.5 天内修不绿，回到 0.1.19 线最新补丁 0.1.19.post6，在文档里写明原因。

### D3 运行形态：自建 Web 工作台为主，CLI 为辅，JiuwenSwarm 做兼容验证

Web（FastAPI + React，直接驱动 openJiuwen SDK）是评委主入口：能控制会话隔离、排队、预置样例、一键重置，最适合“30 分钟、多人轮流”。

Web 后端就是“可信宿主”：人在页面上点确认，后端签发一次性确认，正好补上初赛缺的确认桥。

CLI 保留现有 run_case 终端交互，写进部署说明作为备用入口。

JiuwenSwarm：安装同一套 SwarmSkill、专家团、连接器，跑到意见书草稿，录屏放进视频和生态说明。裁决与定稿仍在 Web 完成；stdio 下没有可信确认通道，保持初赛的拒绝策略。

### D4 模型：国内可用的 OpenAI 兼容接口，实测后选定

沿用初赛的四个别名：主模型（主审与审查员）、读取模型（录入员）、判定模型（工具内语义判定，可低一档）、VLM（扫描页转写）。

候选渠道：华为云 MaaS（与主办方生态一致，JiuwenSwarm 原生支持）、阿里云百炼、DeepSeek 官方、硅基流动。

选型方法见 FIN-T22：同样的案件、同样的提示词，比较工具调用合法率、字段受理率、结论一致率、BLOCKER 误放行、单案 token 与耗时。BLOCKER 误放行必须为 0；选最稳的，不追最强的。

不使用公司内部模型、算力或数据。

### D5 部署：Docker Compose 一键启动 + 一台云主机

本地：deploy/up.sh 或 docker compose up -d 一条命令起服务。

线上：建议华为云 ECS；HTTPS；访问口令；同时最多 2 个真实运行，其余排队；单次运行 token 上限；每日预算告警；容器异常自动重启。

### D6 演示数据：全部合成

场景 A 用 dev 案件，场景 B 用 evolution 案件；封存 test 只在 WS8 用一次。

评委也可上传自己的材料包；对类型、大小、页数、加密 PDF、空包给出明确提示，不崩溃。

### D7 回放模式：只做补充，不做主路径

保存一次真实运行的完整事件流，页面可回放，顶部常驻“回放：某日真实运行记录”。

用途：模型额度用尽时兜底，或评委想在 1 分钟内看完全程。默认入口永远是实时运行；是否被接受列为主办方问题 Q7。

## 目标架构与演示场景

评委在 Web 上发起审核，openJiuwen agent_teams 组织六个 Harness 智能体协作；所有事实和结论都经 MCP 工具校验后落库，人只在关键点裁决。

目标架构 · 六层主链路 + 生态两端

高亮的 Harness 层就是对“用不用 harness”的回答：每个角色都是一个 openJiuwen DeepAgent，约束靠 Rail 和工具实现，不靠提示词。

分层说明（自上而下）：

交互层：Web 工作台，含案件、实时协作看板、证据视图、人审裁决、意见书、口径与经验；CLI 备用。

应用服务：FastAPI；会话隔离、排队与并发上限、token 预算、SSE 事件流、一次性确认签发器。

协作层（openJiuwen agent_teams）：主审为 Leader，另有五名成员；6 个任务带依赖；verifier/challenger 复核；成员间补录回路；SwarmFlow 作为确定性降级编排。

角色内核（openJiuwen Harness）：每个角色一个 DeepAgent；Rail 负责角色工具守卫、人审中断、Skill 加载、预算与停止条件、上下文处理、轨迹与演进。

工具层：MCP 服务 lr，25 个工具按角色裁剪；原文页码行号、引用校验、字段规格、20 项检查、语义判定、签章可见性、口径、意见书；金额和日期一律由代码判断。

状态与审计：SQLite，保存案件、事实、结论、裁决、口径和追加式审计。

演进与评测：openJiuwen agent_evolving 采集轨迹，产出方法经验草案，人批后生效；evals 负责结果、证据、轨迹、人审评分。

openJiuwen 组件映射（ecosystem_report.md 的骨架，复赛要逐行补上调用链路和实测证据）：

| openJiuwen 组件 | 在本作品中的作用 | 代码位置 | 是否核心链路 |
| --- | --- | --- | --- |
| agent_teams（TeamLifecycle、LeaderSpec、TeamMemberSpec、任务与事件） | 六角色组队、任务派发、复核、消息 | harness/team_spec.py、harness/run_case.py | 是 |
| harness（DeepAgentSpec、RailSpec、register_rail_provider） | 每个角色的运行内核与 Rail 扩展点 | harness/team_spec.py、harness/guard.py、harness/inject.py | 是 |
| harness.rails.interrupt（ConfirmInterruptRail） | 裁决、口径生效、定稿三个高风险工具的人审中断 | harness/confirmation.py | 是 |
| harness.rails.evolution（EvolutionReviewRuntime；TeamSkillEvolutionRail 目前只接在旧版 swarm/ 路径，复赛要接入主线或在文档中注明） | 方法经验草案与审批 | harness/evolution.py | 是（场景 B） |
| agent_evolving（TrajectorySpanProcessor、EvolutionSignal） | 轨迹采集与演进信号 | harness/evolution.py | 是 |
| agent_teams.workflow（SwarmFlow：run_workflow、AgentBackend） | 确定性编排；Team 模式不稳时的降级路径 | flows/loan_review.py、harness/flow_runner.py | 降级路径 |
| core（Runner、MCP 配置、模型客户端、会话交互） | 模型接入、MCP 挂载、人机交互 | 多处 | 是 |
| JiuwenSwarm（WorkSwarm） | 安装并运行本作品的 SwarmSkill、专家团、连接器 | deploy/workswarm/ | 兼容验证 |
| Agentic Hub | 资产发布与分发 | ecosystem/ | 贡献 |

场景 A：一笔放款材料的协作审核（主演示）

评委选择预置案件（或上传材料包）和审核基准日，立案。

主审按 Skill 建 6 个任务；录入员给 11 份材料分类，按字段规格引用原文行号提交字段；被拒收时按工具提示自我纠正，页面上可见。

条件解析员拆解批复条件；三名审查员并行跑 20 项检查；发现疑点时向录入员发补录请求。

verifier/challenger 复核；主审汇总待裁决项，一次列全。

审核员在 Web 上逐项裁决；点击确认后，后端签发一次性确认，主审执行记录。

生成意见书草稿并定稿；每条结论都能点开看到原文页与行。

演示案件里要能看到的典型问题（以合成数据实际预埋为准）：大小写金额冲突、收款人与交易对手不一致、发票重复使用、期限或日期越界、缺决议类材料、签署版合同条款被改动。

场景 B：经验沉淀与复用

对场景 A 的某项裁决勾选“沉淀为口径”；主审生成口径草案并干跑，页面展示它对历史案件的影响。

审核员批准后口径生效；BLOCKER 级检查不能被口径放宽。

运行同类案件，对应事项不再进入人工，结论引用口径编号。

展示方法经验草案：只影响调查步骤与表述，必须人批，不能改变结论。

场景 B 的证据：evolution 集 E1→E6 每笔初始人工待办数（真实模型 + 明确标注的模拟审核员）。

## 工作分解（WS0–WS8）

九个工作流按依赖排序；WS2（真实模型）和 WS3（Web）是关键路径，其余围绕它们并行。D0 = 12-07，D20 = 12-27。

### WS0 仓库与工程基础（D0–D1）

FIN-T01 P0【人 + AI】建个人仓库 loan-review-swarm（GitHub 或 AtomGit 选一个为主，另一个做镜像）。首个提交导入初赛源码并打 tag prelim-2026-11，提交说明写明“导入初赛提交版本”；之后小步提交，保留真实开发历史。

FIN-T02 P0【AI】清理：删掉 README 里的本机绝对路径；核对 .gitignore 已排除 .env、var/、data/test/、运行报告；跑 detect-secrets 与 check_forbidden.py。验收：两项检查 0 命中。

FIN-T03 P1【AI】启用 .github/workflows/ci.yml，只跑离线检查，不调用模型。

FIN-T04 P0【AI】建 specs/80-final-demo/，按“给执行 AI 的说明”更新 AGENTS.md 与 constitution。

### WS1 openJiuwen 升级（D0–D2，时间盒 1.5 天）

FIN-T10 P0 升级到 PyPI 最新稳定版并修复。验收：make test、make smoke-agent、make mcp-check 全部通过；API 差异写入 docs/20-openjiuwen-upgrade.md。

FIN-T11 P0 复核初赛探针 S7：关闭文件系统能力后，SkillTool 能否加载 Skill（最新 develop 的 openjiuwen/harness/tools/skills/skill_tool.py 仍经 operation.fs() 读文件）。仍不行：保留内联回退，列为 WS6 候选；已支持：改回 SkillUseRail 正常加载。

FIN-T12 P1 在干净环境复现初赛记录的“团队构建需额外安装 OTLP exporter”（最新版把 OTLP 放进 observability 可选依赖）。能复现：列为 WS6 候选；不能：记录后关闭。

FIN-T13 P2 若替换成本低于半天，把轮数、超时、token 上限改用 Harness 内置 TaskCompletionRail 的停止条件；共享用量账本保留。

### WS2 真实模型端到端（D1–D10，关键路径）

FIN-T20 P0【人】开通至少两家模型 API，在本机 .env 填写 LR_MODEL_MAIN__*、LR_MODEL_READER__*、LR_MODEL_JUDGE__*、LR_MODEL_VLM__*；AI 不接触密钥原文。

FIN-T21 P0 单角色冒烟：make eval-agent AGENT=doc_clerk EXECUTE=1，再依次跑其余五个角色。

FIN-T22 P0 模型对比：dev-001、dev-002 × 2–3 个候选 × 各 2 次；输出对比表（工具调用合法率、字段受理率、结论一致率、BLOCKER 误放行、单案 token、单案耗时）；选定后写入 docs/21-model-selection.md，并据实测定出单案耗时与 token 上限。

FIN-T23 P0 全团队真实运行：make run CASE=data/v2/dev/dev-001 跑到人审前；修任务图错误、复核死循环、补录循环、工具误用、超时。

FIN-T24 P0 dev 全集评测：make eval CASES=<全部 dev 编号> EXECUTE=1。硬门槛：BLOCKER 误放行 = 0。记录结论准确率、人工待办数、token、耗时。

FIN-T25 P0 提示词与 Skill 迭代只用 dev；每次改动前后各跑一次评测并保留报告。

FIN-T26 P0 编排切换判断，沿用初赛阈值：Team 模式任务图出错率 > 10% 或复核死循环 > 5%，演示改用 SwarmFlow；两种模式 Web 都能切换。

FIN-T27 P0 evolution 集 E1→E6 真实运行，裁决由明确标注的模拟审核员完成，产出每笔初始人工待办数，作为场景 B 证据。

FIN-T28 P1 开启 VLM 转写，评测 57 张扫描页的字段受理率；不稳时演示以数字 PDF 为主，扫描页展示“低置信 → 人工核验”。

FIN-T29 P1 消融实验（用于“生态使用前后对比”）：单 Agent（已有 harness/single.py）对比六角色团队；Team 对比 SwarmFlow（已有 evals/compare_orchestration.py）；有无口径对比。

验收：两个演示案件用选定模型连续 3 次跑通，不崩溃，BLOCKER 误放行为 0，耗时与 token 不超过 FIN-T22 定出的上限。

### WS3 Web 工作台（D4–D11，关键路径）

页面（中文界面）：

引导页：一句话介绍、三步引导、预置案件卡片（标出每个案件预埋的问题类型）、“开始审核”。

运行页（核心）：六角色状态卡（当前任务、工具调用数、token）；实时时间线（建任务、工具调用、拒收与纠正、补录消息、复核投票）；20 项检查进度（通过、不符、待人工）。

证据视图：任意结论 → 原文页图像 + 行号高亮 + 字段提交历史。

人审页：待裁决清单；每项给出结论、证据、建议；动作为同意、驳回、补件、沉淀为口径；确认后由后端签发一次性确认。

意见书页：草稿 → 定稿；导出 HTML 与 Markdown。

口径与经验页：口径草案与影响预览、批准、退役；方法经验草案的批准与驳回。

评测页（只读）：dev 评测、消融对比、演进曲线；每个数字标明来源报告。

工程要求：

后端新增 src/loanreview/web/（或改造 api/）：运行管理器给每次运行独立的状态目录和独立的 MCP 子进程（复用 McpProcess）；并发上限 2，其余排队并显示位次。

把 openJiuwen 团队事件、工具调用、轨迹转成前端事件，经 SSE 推送，断线可续。

确认签发器绑定 Web 会话、当前中断编号、原始参数和资源快照，沿用 harness/confirmation.py 的规则。

访问口令由环境变量配置；单次运行设 token 上限；失败时展示原因和已完成部分，可一键重试。

上传校验：类型、大小、页数、加密 PDF、空包、非材料文件，都给出可读提示。

一键重置演示数据（复用 scripts/demo_workspace.py）。

旧 web/ 中的 PDF 预览、SSE、通用组件可复用，页面按新流程重做。

验收：Playwright 脚本用录制的事件流跑通场景 A、B 的界面流程；真实模型下人工完整走通一次。

### WS4 部署与稳定性（D8–D12）

FIN-T40 P0 Dockerfile（Python 3.11 + uv sync --frozen + 前端构建产物 + 可选中文 Tesseract）、docker-compose.yml、deploy/up.sh、不含密钥的 .env.example；尽量同时构建 amd64 与 arm64 镜像。

FIN-T41 P0【人】开通云主机、域名与证书；【AI】写部署脚本与手册：HTTPS、口令、健康检查、自动重启、日志轮转。

FIN-T42 P0 稳定性测试：脚本模拟 3 位评委轮流操作 40 分钟（选案件 → 运行 → 裁决 → 导出），记录错误、内存、耗时。验收：0 崩溃、0 卡死。

FIN-T43 P0 成本护栏：单次运行 token 上限、每个口令每日运行次数上限、全局每日预算告警。

FIN-T44 P0 干净环境部署验收：在一台没装过依赖的机器上按 README 从零部署，记录耗时，目标 15 分钟内。

### WS5 生态资产打包与发布（D5–D11）

清单、格式与验收见“生态贡献计划”。全部资产 12-18 前提交 Hub 审核。

### WS6 社区 issue/PR（D5–D11）

候选与流程见“生态贡献计划”。全部 PR 12-18 前提交，给维护者留评审时间。

### WS7 文档、PPT、视频（D13–D18）

四份文档 + 作品包 README，提纲见“提交物清单”。

PPT 19 页左右；视频控制在 4 分 50 秒内。

截图：每个页面一张，另加 JiuwenSwarm 运行截图、Hub 资产页截图、PR 页面截图。

### WS8 冻结与最终评测（D12）

12-19 冻结源码；之后只修 P0 缺陷，每个修复单独提交并写明原因。

按 docs/18-final-evaluation.md 用选定模型对封存 test 跑一次（入口已有日期守卫、源码冻结校验和一次性标记）。结果原样写进技术方案，未达标项同样列出。

## 生态贡献计划

目标：6 类、约 10 个能独立使用的 Hub 资产，加 2–4 个真实 issue/PR，全部在 12-18 前提交。质量优先：每个资产都要有 README、输入输出、依赖、使用示例，并在 SDK 或 JiuwenSwarm 中实际跑过。

Agentic Hub 发布要点（来自 Hub 官方文档）：

可发布 7 类：Skill、Swarm Skill、插件、连接器、专家、专家团、系统插件。网页“+ 发布”、POST /api/v1/plugins 接口、agentichub 命令行三种方式走同一条审核。

审核分“审查中 → 审核中 → 发布成功或失败”，通过前市场不展示新版本；审核时长未公开，所以要早交。

版本号用三段数字（如 1.0.0），不加 v；包名以小写字母开头，只含小写字母、数字、连字符，最长 64 字符。

Skill 与 Swarm Skill 上传目录（根部有 SKILL.md，目录名等于 name）。Swarm Skill 的 frontmatter 必须是 kind: swarm-skill，至少 2 个角色且 id 不重复。Hub 命令行的测试显示，kind: team-skill 可以通过校验，但运行类型被识别成普通 Skill。

插件、连接器、专家、专家团上传 zip，manifest.json 的 package_type 分别为 plugin、mcp、agent_template、agent_group。连接器走本地 stdio 时，mcp.json 要含 command。

agentichub 命令行还没上 PyPI：从 openJiuwen skillhub 仓库的 cli/openjiuwen_agentichub/ 以可编辑方式安装，用 init、validate、pack、publish。

登录方式以站点为准；JiuwenSwarm 的发布文档写的是用 GitHub 或 GitCode 账号授权，不单独注册。

资产清单：

| 优先级 | 类型 | 建议包名 | 内容 | 复用价值 | 验收 |
| --- | --- | --- | --- | --- | --- |
| P0 | Swarm Skill | loan-disbursement-review | 六角色团队：roles、含 mermaid 的 workflow.md、bind.md、dependencies.yaml；补 scripts/workflow.py（SwarmFlow 可执行编排） | 对公放款、授信审核可直接用；“原文先行 + 规则判定 + 人裁决”的协作模式可迁移到理赔、采购审批 | kind 改为 swarm-skill；agentichub validate 与 JiuwenSwarm /teamskills validate 通过；在 JiuwenSwarm 跑通一笔 |
| P0 | 连接器 | loan-review-mcp | lr 服务的 25 个工具，stdio 方式；--role 固定角色以裁剪工具；需要模型的工具用 token-schema.json 声明变量 | 其他团队可直接搭放款审核 Agent | JiuwenSwarm 安装后工具可发现、可调用 |
| P0 | 专家团 | corporate-loan-review-team | Leader 为主审，另有 5 名成员；团级说明与能力标签 | JiuwenSwarm 专家团广场一键安装使用 | 安装 → “使用” → 跑到意见书草稿，录屏 |
| P0 | 插件 | strict-confirm-rail | 一次性人审确认 Rail：绑定工具名、参数哈希、资源快照版本；禁用“总是允许”；消费即失效，防重放、跨案、跨角色 | 任何带不可逆操作的 Agent（转账、发布、删除、审批） | 附不依赖放款业务的独立示例（假转账工具）与测试：重放、篡改参数、跨会话均被拒 |
| P0 | Skill | cn-amount-date-check | 中文大写金额解析、大小写一致性、期限与日期计算；scripts/ 放纯函数和测试，脱离本项目也能运行 | 所有中文金融单据类 Agent | 脚本单测通过；SKILL.md 有输入输出示例 |
| P0 | Skill | evidence-grounded-extraction | 按字段规格引用原文行号提交字段；被拒收后如何自我纠正；不从文件名或答案取值 | 任何带证据抽取的场景（合同、发票、法律文书） | 配合连接器或任意带行号的读文档工具可用 |
| P1 | Skill | credit-approval-conditions | 授信批复放款条件拆解：跨页、无编号、复合条件不拆碎；合并现有 lr-condition 与 lr-conditions | 银行授信类 Agent | 用 dev 批复样例验证 |
| P1 | 专家 | loan-document-clerk | 单据录入专家：人设 + Skill + 连接器（--role doc_clerk） | 可单独加入任何团队 | JiuwenSwarm 中作为成员可用 |
| P1 | 专家 | payment-purpose-reviewer | 用途与受托支付审查专家 | 同上 | 同上 |
| P2 | 连接器 | evidence-doc-reader | 从 lr 拆出的通用文档层：PDF 与图片 → 稳定页码与行号、检索、引用校验，不含放款规则 | 任何文档审阅 Agent | 独立 README 与示例 |

issue/PR 计划。openJiuwen 的贡献流程写明：在 AtomGit 上 Fork，向 develop 分支提 PR，Issue 也在 AtomGit 提交；每条 commit 的作者邮箱都要被 CLA 覆盖。

| 优先级 | 仓库 | 类型 | 内容 | 前置条件 |
| --- | --- | --- | --- | --- |
| P0 | agent-core | issue + 代码 PR | 关闭文件系统与 Shell 能力时仍能只读加载 Skill，不向模型暴露文件工具；安全敏感场景需要 | FIN-T11 在最新版复现 |
| P0 | agent-core | 文档 PR | 中文实践：团队成员按角色裁剪 MCP 工具（每个成员独立端点，模型侧工具名为 mcp_<server>_<tool>） | 无 |
| P1 | agent-core | issue，讨论后再 PR | ConfirmInterruptRail 增加“严格一次性确认”选项：参数哈希绑定、禁用记住同意、防重放 | 先开 issue 征求维护者意见 |
| P1 | agent-core | issue 或 PR | 团队构建对 OTLP exporter 的依赖（惰性导入，或在文档说明需要的 extra） | FIN-T12 复现 |
| P1 | skillhub 或 jiuwenswarm | issue | 发布资产、JiuwenSwarm 联调中遇到的真实问题 | 实际遇到 |

PR 规则：小而聚焦，一次只改一处逻辑；代码改动带测试；提交信息用 <type>(<scope>): <subject>；描述写清背景、复现、改法、测试。生态说明里列出链接和当前状态（已合入、评审中、待回复）。

## 时间表与里程碑

12-19 冻结代码，12-26 提交，比 12-27 截止早一天；关键路径是真实模型联调和 Web 工作台。M1 或 M2 延误超过 2 天，立即砍掉全部 P2 任务。

复赛时间线 · 6 条工作流、5 个里程碑与截止日

真实模型与 Web 两条线在 12-11 至 12-17 重叠，这一周决定能否按时冻结。

里程碑与门槛（到点未达成，当天在日报里写明原因和追赶办法）：

M1（12-11 周五）：六角色用真实模型跑通 dev-001 到人审前；主模型选定。

M2（12-14 周一）：在 Web 上用真实模型跑通场景 A 全流程；第一个 issue 与文档 PR 已提交。

M3（12-18 周五）：场景 B 跑通；Docker 与在线地址可用；全部 Hub 资产提交审核；全部 PR 提交。

M4（12-19 周六）：代码冻结；封存集一次性评测完成；40 分钟稳定性测试 0 崩溃。

M5（12-26 周六）：材料打包提交；12-27 只作余量。

逐日安排（给执行 AI 排期用）：

| 日期 | 主要产出 | 【人】要做的事 |
| --- | --- | --- |
| 12-07 一 | 导入代码、清理、建 specs/80；升级分支开工 | 发主办方问题；建仓；注册 AtomGit 并签 CLA；开通模型 API；取得公司书面同意 |
| 12-08 二 | 升级完成或回退；单角色真实模型冒烟 | 写入 .env |
| 12-09 三 | 模型对比；FIN-T11、FIN-T12 复现 | — |
| 12-10 四 | dev-001 全团队真实运行，修编排问题 | — |
| 12-11 五 | M1；Web 后端运行管理器与 SSE 开工 | 开通云主机 |
| 12-12 六 | dev 第一轮评测；Web 运行页；SwarmSkill 修正 kind | — |
| 12-13 日 | 提示词与 Skill 迭代；Web 人审页；连接器与专家团打包 | 审演示案件的业务合理性 |
| 12-14 一 | M2；提交第一个 issue 与文档 PR | 过目 issue 与 PR |
| 12-15 二 | E1→E6 真实运行；口径与经验页；Dockerfile | — |
| 12-16 三 | 场景 B 跑通；云主机部署；抽取 Rail 插件并写测试 | — |
| 12-17 四 | JiuwenSwarm 兼容验证；代码 PR；消融实验 | 过目 PR |
| 12-18 五 | M3；稳定性测试第一轮 | 过目并发布 Hub 资产 |
| 12-19 六 | M4：冻结、封存集评测、40 分钟稳定性测试 | 确认冻结 |
| 12-20 日 | 修 P0；截图；文档开写 | — |
| 12-21 一 | technical_solution.md、architecture.md | — |
| 12-22 二 | deployment.md、ecosystem_report.md；PPT 初稿 | 审 PPT |
| 12-23 三 | 视频脚本与录屏 | 配音 |
| 12-24 四 | 视频剪辑、字幕；PPT 定稿 | 审视频 |
| 12-25 五 | 干净环境部署验收；逐项核对清单；打包 | 终审 |
| 12-26 六 | M5 提交 | 提交 |
| 12-27 日 | 余量 | — |
| 12-28 至 12-31 | 评审期在线值守，每天巡检 | 值守 |

## 提交物清单

作品包只放文档、视频、PPT 和 README；源码和示例数据放个人仓库。目录沿用通知里的建议，最终以主办方“DEMO作品提交样例”附件为准（见 Q1）。

DEMO-奔向AGI-放款审核蜂群/├── docs/│   ├── architecture.md          # 系统架构设计│   ├── technical_solution.md    # 核心技术方案│   └── deployment.md            # 部署说明├── demo/│   └── demo_video.mp4           # 演示视频├── ecosystem/│   └── ecosystem_report.md      # 生态使用与贡献说明├── presentation/│   └── defense.pptx             # 决赛答辩 PPT└── README.md                    # 仓库地址、在线体验地址、简介与运行说明

各文件必含内容：

| 文件 | 必含内容 |
| --- | --- |
| README.md（作品包） | 仓库地址；在线体验地址与口令；一句话简介；三步体验；本地部署入口；团队与联系方式 |
| architecture.md | 总体架构图；分层职责；六角色与任务依赖图；数据流（单据 → 事实 → 检查 → 结论 → 裁决 → 意见书）；部署架构；安全边界（角色凭据、一次性确认、审计） |
| technical_solution.md | 问题与目标；核心设计（原文先行、分权、一次性确认、失效重算、口径与经验分离）；执行与协作机制（任务图、复核、补录、降级、预算）；openJiuwen 使用摘要；评测方法与结果（dev、演进、封存集、消融，含未达标项）；创新点；当前范围、已知限制、后续规划 |
| deployment.md | 项目简介；环境与版本要求；Docker 一键部署；源码运行；配置项表（四个模型别名、开关、预算、口令）；外部服务依赖；示例数据获取；常见问题；重置演示数据 |
| ecosystem_report.md | 生态使用：组件 → 功能 → 接入方式 → 调用链路 → 代码位置，加使用前后对比数据。生态贡献：资产表（类型、名称、功能、场景、复用价值、Hub 链接、审核状态）；issue/PR 表（链接与状态）；调用示例 |

PPT 页序（建议 19 页，PPTX）：

封面：作品名、团队、赛道

痛点：放款前跨材料反复核对，依据分散

用户与时机：放款审核员，材料齐备后、放款前

核心创意：原文证据、规则判定、人做裁决

演示流程总览（场景 A、B）

总体架构

六角色与任务依赖图

Harness 设计：Rail 怎么实现权限、确认、预算、演进

证据链：原文行号 → 字段 → 检查 → 结论

人审与口径沉淀（场景 B）

可靠性：失效重算、降级、预算、容错

评测体系与结果

消融对比：单 Agent 对团队、有无口径

openJiuwen 生态使用

Agentic Hub 资产贡献

issue 与 PR

DEMO 截图

局限与下一步

团队介绍

视频脚本（目标 4 分 40 秒，1920×1080，H.264，配音与字幕都做）：

| 时间 | 画面 | 解说要点 |
| --- | --- | --- |
| 0:00–0:20 | 痛点与场景 | 放款前要在批复、合同、发票、支付材料之间反复核对 |
| 0:20–0:40 | 一句话方案 + 架构图 | 六个角色；原文先行、规则判定、人做裁决 |
| 0:40–3:00 | 场景 A 实录，长段倍速并在画面标注倍数 | 立案 → 协作 → 拒收与纠正 → 人审 → 意见书 |
| 3:00–3:50 | 场景 B 实录 | 裁决 → 口径草案 → 人批 → 下一笔人工减少 |
| 3:50–4:20 | 生态 | Hub 资产页、JiuwenSwarm 运行、PR 页面 |
| 4:20–4:40 | 结果与结尾 | 评测数据（注明模型与样本数）、在线地址 |

导出后用 ffprobe 核对分辨率、时长、文件大小（不超过 500MB）；全部画面用真实运行录屏，不出现密钥、公司名或客户名。

## 风险与降级预案

最大风险是真实模型下的编排稳定性和单案耗时；两者都有现成的降级路径。

| 风险 | 早期信号 | 预案 |
| --- | --- | --- |
| 真实模型下团队编排不稳（建错任务、复核死循环） | FIN-T23、FIN-T24 中任务图出错率 > 10% 或死循环 > 5% | 演示切 SwarmFlow（已实现），Web 保留模式切换 |
| 单案耗时太长，评委等不及 | 超过 FIN-T22 定出的上限 | 选中等规模案件；三名审查员并行；页面显示进度；提供标注清楚的回放 |
| 模型额度、限流或服务故障 | 429 或 5xx 增多 | 两家供应商互为备份；单次运行上限；排队；回放兜底 |
| openJiuwen 升级改动太大 | 1.5 天未修绿 | 回退 0.1.19.post6，在文档说明 |
| Hub 审核赶不上截止 | 12-22 仍显示审核中 | 提交审核中截图、资产 ID 和源码链接（通知允许提交阶段性证明） |
| PR 未合入 | 维护者未回复 | 通知没有要求合入；列出链接与状态 |
| 云主机不稳 | 健康检查失败 | 自动重启；本地 Docker 方案写进部署说明；12-28 至 12-31 每天巡检 |
| 扫描件识别差 | 扫描页字段受理率低 | 演示以数字 PDF 为主，扫描件展示“低置信 → 人工核验” |
| 与本职工作的合规冲突 | 公司未给书面同意 | 开工前取得书面同意；不用公司代码、数据、名称；每次 push 前跑禁用词检查 |
| 时间不够 | M2 延误超过 2 天 | 砍掉全部 P2；P1 只保留 credit-approval-conditions 和一个专家；保住全部 P0 |

## 需要向主办方确认的问题

今天就发，先发 Q1–Q8 这 8 条必问；每条都写了没回复时的默认做法，执行不等答复。

必问：

| 编号 | 问题 | 为什么要问 | 没回复时的默认做法 |
| --- | --- | --- | --- |
| Q1 | 材料在哪个平台或邮箱提交？12-27 截止是北京时间几点？截止前能否重复提交覆盖？“DEMO作品提交样例”附件在哪里下载？ | 决定打包格式和最后时间点 | 12-26 晚提交；按通知中的目录结构打包 |
| Q2 | 源码仓库必须公开吗？截止后还能提交吗，评审以哪个 commit 为准？会看提交历史吗？ | 决定公开时间和冻结方式 | 公开仓库；12-26 打 tag final-demo；评审期只修线上故障并单独记录 |
| Q3 | 评委以在线地址体验还是本地部署为主？有几位评委、会不会同时体验、体验时段是不是 12-28 至 12-31？在线地址要保持到 1 月路演吗？ | 决定并发容量、值守时间和费用 | 以在线地址为主；支持 2 个并发真实运行加排队；保持到路演结束 |
| Q4 | 在线体验能否加访问口令（防滥用、控制模型费用）？口令写在哪里给评委？ | 公网地址会被扫 | 加口令，写在作品包 README |
| Q5 | 评委本地部署时有没有自己的模型 API Key？能否由我们提供限额的临时 Key？ | 本地部署离不开模型 | 材料里不放明文 Key；部署说明让评委填自己的 Key，体验以在线地址为主 |
| Q6 | Agentic Hub 资产需要“发布成功”，还是“已提交、审核中”即可？审核一般多久？必须公开可见吗？ | Hub 审核时长未公开 | 12-18 前提交公开资产；截止时附状态截图与资产 ID |
| Q7 | 在保留实时运行的前提下，提供“真实运行记录回放”作为补充是否可以？视频里对长流程倍速剪辑（标注倍数）是否可以？ | 通知写着“不能仅通过预设结果展示” | 都做，并在页面与视频中明确标注 |
| Q8 | issue/PR 以 AtomGit 的 openJiuwen 仓库为准，还是 GitHub 的 openJiuwen-ai 也算？需要合入才计分吗？怎么认定是本队贡献，需要登记账号吗？ | openJiuwen 在 AtomGit 收 PR，而通知列的是 GitHub 链接 | 在 AtomGit 提交；生态说明里列出账号与链接 |

补充：

| 编号 | 问题 | 为什么要问 | 没回复时的默认做法 |
| --- | --- | --- | --- |
| Q9 | 决赛是否给晋级队伍提供模型额度（如华为云 MaaS）或云资源？ | 费用 | 自费，选性价比高的模型 |
| Q10 | 是否要求 openJiuwen 或 JiuwenSwarm 的特定版本？ | 升级决策 | 用最新稳定版 |
| Q11 | 初赛阶段已写的代码作为基础继续开发可以吗？运行形态从命令行升级为 Web，是否算“合理优化”？ | 原创与方向一致性 | 可以；保留初赛 tag 作为佐证 |
| Q12 | 报名须知写作品知识产权由主办方、参赛者和赛事平台共享，这与仓库采用 Apache-2.0 开源是否冲突？需要提交在职单位的知情或授权证明吗？ | 参赛人的在职单位有同方向业务 | Apache-2.0；自备单位书面同意，不随材料提交 |
| Q13 | 第三方代码占比有没有上限？ | 初赛宪章写过“不超过 30%”，来源不明 | 按不超过 30% 自查并在文档说明 |
| Q14 | 作品包能否附合成示例数据，还是只放仓库或 Release？压缩包大小上限是多少？ | 体积 | 示例数据放仓库 Release，并提供生成命令 |
| Q15 | 1 月路演的形式与时长是什么？是否现场演示？是否沿用这次的 PPT 和视频？ | 准备讲稿 | 准备 8 分钟讲解加现场演示版 |
| Q16 | 决赛阶段能否调整团队成员？团队介绍需要哪些信息？ | PPT 团队页 | 按现有成员 |

## 需要你本人完成或拍板的事

这些事 AI 做不了或不该替你做；前 6 项要在 12-08 前完成，否则 WS2、WS5、WS6 会卡住。

☐ 发出主办方问题 Q1–Q8，并下载“DEMO作品提交样例”附件

☐ 取得公司书面同意：作品与本职业务同方向、仓库公开、知识产权与主办方共享；并确认不使用公司代码、数据、客户名与系统名

☐ 准备本机禁用词表（公司名、客户名、系统名、需求编号等），给 check_forbidden.py 用，不入库

☐ 开通至少两家模型 API，亲手写入本机 .env

☐ 注册 AtomGit，Fork openJiuwen 仓库并签 CLA（提交邮箱要被 CLA 覆盖）；登录 Agentic Hub（按站点提示，预计用 GitHub 或 GitCode 授权）

☐ 建个人仓库，决定公开时间

☐ 定预算上限：模型费用、云主机费用（覆盖到 1 月路演）

☐ 开通云主机、域名与 HTTPS 证书

☐ 审一遍演示案件和预埋问题的业务合理性（你最懂放款业务）

☐ 每次对外动作前过目：公开仓库、发布 Hub 资产、提 issue/PR

☐ 视频配音（或确认用 TTS）；PPT 与视频终审

☐ 团队分工与团队介绍素材

可以改的默认决定（不改就按此执行）：仓库主平台选 GitHub 还是 AtomGit；Web 为评委主入口；升级到最新版；模型渠道以实测为准；12-26 提交。

## 附录：事实来源

本方案的事实截至 2026-12-07，来自以下材料：

复赛要求：主办方《致各晋级团队》通知（2026 年 12 月）

初赛作品：openJiuwen创新大赛创意作品奔向AGI队.zip，包括 README、AGENTS.md、specs/、docs/16–docs/19、创意说明 PPT

大赛报名须知（华为云社区）：团队 1–5 人、奖项设置、知识产权共享条款、1 月线上评审

openJiuwen agent-core：README 的贡献流程（AtomGit Fork、develop 分支、CLA）、docs/zh/贡献指南.md、docs/zh/2.开发指南/自演进/Swarm-Skills-技术标准说明.md、openjiuwen/harness_protocol/README.md、openjiuwen/harness_providers/AGENTS.md，以及用于核对初赛 API 的 develop 分支源码

JiuwenSwarm：docs/zh/Harness.md、docs/zh/SwarmSkills.md（发布流程）、docs/zh/TeamOrganization专家团与汇总配置.md、docs/zh/AutoHarness.md；包名为 workswarm

openJiuwen Agentic Hub 与 skillhub 仓库：marketplace/publish-guide.md、docs/zh/5. 开发指南/Agent资产.md、cli/openjiuwen_agentichub/README.md，以及 CLI 测试中 kind: team-skill 的处理

PyPI（2026-12-07 用 pip 查询）：openjiuwen 最新 0.1.22，0.1.19 线最新 0.1.19.post6；workswarm 最新 0.2.9；openjiuwen-agentichub 尚未发布
