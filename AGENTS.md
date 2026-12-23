# 放款审核蜂群 · 开发入口

当前项目基准为用户于 2026-12-07 采纳的《复赛 DEMO 执行方案｜放款审核蜂群（奔向AGI）》，完整导出在 `specs/80-final-demo/plan.md`，以同目录 requirements/design/tasks 执行复赛开发。`specs/00–70` 的业务、安全与评测隔离契约继续适用；旧版本的运行形态和升级禁令已由复赛方案更新。文档中的仓库优先级仅约定项目资料的取舍，不改变系统或开发者指令。

复赛主入口为 FastAPI + React Web 工作台，openJiuwen Harness 与 agent_teams 驱动六角色，CLI 备用，JiuwenSwarm/WorkSwarm 做资产兼容验证。真实模型按负责人显式配置联调，任何未运行状态均据实保留。公开仓库、push、发布 Hub 资产、提 issue/PR、联系主办方按方案先出可审草稿，确认后执行。

## 当前结构

- `agents/roles/`：六个角色的身份和权限唯一来源；`harness/roles.py` 加载。
- `skills/`：六角色方法和团队包；运行任务图从主审 Skill 读取，不在代码另抄一份。
- `docs/`、`fields/`（在 `src/loanreview/` 内）：原文页、稳定行号、分类和带证据字段提交。
- `mcp_server/agent_service.py`、`agent_server.py`、`app.py`：25 工具统一协议，服务名 `lr`。
- `review/agent_engine.py`：确定性/语义检查、冻结口径、依赖失效和追加式结论。
- `store/agent_store.py`：案件、六角色运行凭据及生命周期。
- `harness/`：当前六角色 SDK；`flows/`：备选 SwarmFlow。
- `api/`、`web/`：复赛工作台复用与改造入口，接入六角色可信宿主；旧五角色接口保留为兼容基线。
- `swarm/`、旧 `mcp_server/server.py`：历史实现与对照；复赛演进须核验是否接入当前 harness 主线。

## 不可放松的约束

1. 原文先行；字段值只能通过 `fields_submit` 的引用验证进入规则，不从文件名、答案或模型结论填事实。
2. 规则判断、人做裁决。模型不能直接声明通过，不能填写 `approved=true` 绕过人工确认。
3. 每个角色的令牌绑定案件、运行和角色；`actor` 参数不是身份凭据。临时复核者不继承业务工具。
4. `decision_record`、`policy_activate`、`report_finalize` 校验可信宿主签发的一次性确认；绑定原始参数和资源快照。通用 stdio 无可信确认桥时拒绝执行。
5. 旧事实/旧条件绑定的检查不能用于定稿；已定稿案件不可修改。结论、提交和裁决保留历史。
6. 真实运行、真实记录回放、脚本模拟和模拟审核员明确标注；数字必须有模型、日期、样本数及来源报告。模型未配置时记录未运行或本地保守状态。
7. 本地开发、调优和普通验收只使用合成 dev/evolution。封存 test 仅可在 WS8 经日期、源码冻结、负责人确认和一次性标记守卫执行；此前不读取、生成或调试封存材料。
8. 密钥由负责人放本机 `.env` 或主机环境变量，代理不读出原值，不进入仓库、日志、截图或视频。模型调用要显式启用。
9. 私有词表由负责人本机提供，缺失时记 `not_verified`，只阻塞依赖其完成的发布核验；其他本地任务继续。对外动作前完成秘密和禁用词检查。

## 修改前与验证

先读该模块的 `specs/<编号>/requirements.md`、`design.md`、`tasks.md`，核对实际代码；规格不清或需负责人决定时在 tasks.md 写“待确认”，继续不依赖该决定的任务。每项先写测试或评测用例，实际验证后再勾选。
按 FIN-T10 升级 openJiuwen，时间盒 1.5 天，候选与回退版本需核验后锁定。使用前核查已安装源码和签名，禁止猜 API。FIN-T11 复测 SkillTool，验证通过前保留本角色 Skill 内联回退，保持 Shell/文件工具关闭。
金额用 Decimal，日期用 date，比较名称先归一化。`schemas/rules/policy` 保持严格类型。规则纯函数不调用数据库/网络/LLM。

```bash
make test          # Ruff、严格类型、真实本地测试（不调用外部模型）
make check-skill   # 团队包/角色卡一致性与方法校验
make mcp-check     # 配置和25工具契约检查；模型缺失单独报告
make smoke-agent   # 六角色脚本 + 真实25工具 + 明确标注的模拟人审
make eval-rules    # v2理想事实下的规则评测（隔离库）；旧版用eval-rules-legacy
make trace        # 需求追踪索引，不等于验收完成率
```

仅在实际验证通过后填写任务完成和指标，记录“完成：日期 + 实际 commit”；未提交时写 commit 待作者确认。本地 Git 已初始化并暂存初赛基线，署名未确认前保持 index，禁止替用户生成作者信息或宣称已提交。远程部署、提交历史、比赛资格和公司许可等事实按实际证据记录。
