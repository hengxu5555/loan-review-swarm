# 09 开源、数据合规与参赛规则对照

依据：openJiuwen 智能体创新大赛 FAQ（2026 年 10 月版）。规则以组委会最新通知为准。

## 9.1 开源要求对照（获奖后必须完成）

| 要求 | 本仓库做法 | 检查方式 |
|---|---|---|
| Apache-2.0，根目录 LICENSE | 第一天就放 `LICENSE` | `make check-oss` 检查文件存在 |
| 完整可运行源码，可构建可复现 | `uv sync && make datagen && make demo` 一键跑通 | CI 在干净环境跑一遍 |
| README：名称、介绍、架构、场景、依赖、部署、快速上手 | `README.md` 固定这 7 节 | 模板见仓库 |
| 技术方案：设计文档、架构图、测试用例、演示说明 | `docs/` 全部章节 + `tests/` + `docs/08` 演示脚本 | |
| 第三方依赖声明：名称、版本、来源、许可证、作用与占比 | `THIRD_PARTY.md`，由 `scripts/gen_third_party.py` 从锁文件生成后人工补“作用” | |
| 第三方代码 ≤ 30% 有效代码量 | 第三方只以依赖形式引入，**仓库内不拷贝任何第三方源码** | `scripts/count_loc.py` 统计 `src/ web/src datagen evals` 自写代码行数，写入技术报告 |
| 提交历史连续、可追溯 | 小步提交、禁止 force push、提交信息带任务号 | |
| 演示数据为脱敏模拟数据 | 只用 `datagen/` 生成的数据，每页水印 | |
| 不含密钥与内部信息 | `.env` 不入库；`detect-secrets` 预提交钩子 | |

## 9.2 既有项目申报（提交时写进项目文档）

> 本作品为参赛期间新开发的作品。作者在本职工作中接触对公信贷放款审核业务，本作品**经所在公司书面同意**参赛并开源。
> 作品未使用公司或任何客户的代码、需求文档、数据、模型与系统环境；业务规则仅依据公开法规与通用审核实践自行设计；
> 全部演示数据为自行生成的模拟数据。

开工前确认：
- [ ] 公司同意的书面记录（邮件即可）已存档，注明以个人还是公司名义参赛、开源范围
- [ ] 开发使用个人设备与个人账号
- [ ] 仓库中搜索不到任何客户名称、需求编号、内部系统名称（`scripts/forbidden_terms.txt` + 预提交钩子拦截）

## 9.3 数据合规说明（模板，写进技术报告）

| 项 | 说明 |
|---|---|
| 数据来源 | 全部由 `datagen/` 程序生成，随机种子固定，可复现 |
| 授权 | 自有数据，无第三方授权问题 |
| 个人信息 | 不含真实个人信息；姓名、企业名、证件号、账号、发票号均为虚构，证件号故意写错校验位 |
| 规模 | dev 20 笔、test 10 笔、evolution 6 笔，共约 X 份单据、Y 页 |
| 使用范围 | 仅用于开发、评测与演示 |
| 测试集隔离 | test 集开发期间未打开，仅在最终评测运行一次（`data/test/.opened` 时间戳为证） |

## 9.4 模型与外部服务声明

技术报告列出：使用的大模型（名称、版本、提供方、调用方式）、视觉模型（如启用）、openJiuwen 版本、MCP 框架版本。
不需要公开模型权重；需要说明调用方式与使用范围。

## 9.5 openJiuwen 生态使用清单（评审加分项，写进技术报告）

| 生态能力 | 本作品用法 | 代码位置 |
|---|---|---|
| agent_teams（蜂群） | predefined 成员 + scheduled 派发 | `swarm/team_spec.py` |
| 任务复核（verifier / challenger） | 每个审查任务挂复核，支付组加对抗复核 | 主审提示词 + 任务图 |
| Human-in-the-Team | 放款审核员作为 human_agent 入队 | `swarm/runner.py::human_reply` |
| MCP 工具接入 | 业务能力全部经 MCP 暴露 | `mcp_server/` |
| Skill 与 Skill 自演进 | 角色 Skill + evolutions.json 回写 | `skills/lr-*` |
| Swarm Skill | `loan-disbursement-review` 团队技能包，可发布至 Swarm Skills Hub | `skills/loan-disbursement-review/` |
| 可观测 | OTel → Langfuse（可选） | `deploy/` |
