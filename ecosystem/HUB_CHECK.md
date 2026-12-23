# 放款审核蜂群的 AgenticHub 候选工程

2026 年 12 月 23 日使用 [AgenticHub 官方 CLI](https://github.com/openJiuwen-ai/skillhub/tree/9765ab2320cb42dfa799cb9e67a85b644649bb98/cli/openjiuwen_agentichub) 在本机校验。未登录、送审或发布。早期记录对应原始目录，发行目录另行生成。

## 在干净副本中复现

先用项目锁文件安装 Python 依赖。另将上游 skillhub 仓库切到上述版本，在其 cli/openjiuwen_agentichub 目录按官方说明用 Python 3.11.4 以上的独立环境安装。若可编辑安装未能解析模块，可在运行官方命令时将上游的 cli 目录加入 Python 模块搜索路径。

在本项目根目录执行以下步骤，示例中的输出目录必须尚未创建。生成过程读取本地资产，不会自动登录或发布。

```bash
uv run python ecosystem/build_hub_candidates.py ../hub-candidates
agentichub validate ../hub-candidates/credit-approval-conditions
agentichub pack ../hub-candidates/credit-approval-conditions -o ../hub-archives
```

将最后两步的目录名替换为其他候选名即可逐项复核。保留完整目录结构。转换工具沿用四个 Skill 类工程的入口，为其余六个工程写入外层清单。两项 MCP 的启动配置置于标准服务器映射内，保留原命令、参数和权限。扁平开发目录中的验证标记保留历史结果，生成脚本不会预先把校验标为通过。

| 类型 | 候选目录 | 本次解包独立单元测试 |
|---|---|---|
| Skill | credit-approval-conditions 0.1.1 | 11 |
| Skill | cn-amount-date-check | 3 |
| Skill | evidence-grounded-extraction | 1 |
| Swarm Skill | loan-disbursement-review | 依赖业务宿主 |
| MCP | evidence-doc-reader | 1 |
| MCP | loan-review-mcp | 依赖业务宿主 |
| Plugin | strict-confirm-rail | 3 |
| 专家模板 | loan-document-clerk、payment-purpose-reviewer | 依赖身份和工具注入 |
| 专家团 | corporate-loan-review-team | 依赖六角色共享运行 |

10 个发行工程全部通过本地校验、打包和解包复验。5 个带独立测试的包共 19 项单元测试通过，3 个普通 Skill 的脚本自检也通过。未验证原生宿主热加载、市场安装或远程调用。SDK 工作台的真实单案记录另见 [整案实测](../docs/delivery/swarmflow-dev001-20261222.md)。批复条件 0.1.1 修复了页脚与业务要求黏连的问题，使用时必须先核实完整页数。
