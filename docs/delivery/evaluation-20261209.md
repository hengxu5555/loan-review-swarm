# 2026-12-09 后端与评测交付记录

本轮完成 FIN-T13 的本地可行迁移和 WS2 真实运行准备。外部模型调用 **0 次**；未读取封存数据、密钥文件，未提交 Git、发布或启动原生宿主。真实模型质量、模型选型、效果和费用结果仍未观测。

## 已交付

| 项目 | 当前结果 | 证据或入口 |
|---|---|---|
| 原生停止轨道 | 真实 SDK `TaskCompletionRail` 子类接入团队；复用原生轮数/超时与持久共享账本 | `src/loanreview/harness/completion.py`、`tests/harness/test_task_completion.py` |
| 统一授权入口 | 默认无密钥计划模式；显式执行须匹配当前代码/材料/配置/任务指纹 | `evals/campaign.py`、`evals/configs/semifinal.example.json` |
| 六角色/候选/dev20/编排/E1–E6/重复验收 | 真实运行器接线已做离线验证，不以测试替身计模型成功 | 20 个批次，计划 126 案次；`var/evaluation-20261209/plan.json` |
| 扫描评测 | 固定 57 个唯一公开扫描页，原 PDF SHA 校验；真实 VLM 入口接生产原文服务及账本 | `evals/scans.py`；本轮报告 `not_run` |
| 字段受理率 | 只据实际 `field_submissions` 接收/拒收记录；扫描页按引用定位；未知独立保留 | `evals/graders/extraction.py` |
| 安全消融 | 同一 Agent/会话ID连续上下文对照；另 Flow cap=1/3 与 E1→E6 口径开/关 | `flow_sequential_roles`、`evaluation_officer`；未扩充单角色权限 |
| 报告验收 | 案件/重复编号、四模型、持久 case/run/用量、实际轨迹、预算及硬门槛；草稿不计完整演示 | `validate_report`、`--validate-report` |
| 原生宿主探查 | 已检查应用目录、PATH、安装包与配置路径存在性；未检测到宿主安装 | `var/ecosystem-20261209/native-presence.json` |

统一命令、候选配置和限制见 `docs/21-model-selection.md`。示例候选完全是占位符，不能直接发起模型请求。计划默认 600,000 token/案，全部 profile 名义额度 75,600,000 token；这不是已花费额度或实测推荐预算。应由负责人先选小范围、确认候选与预算后再执行。

## 本地验证

使用 `var/upgrade-20261207/.venv`（openJiuwen **0.1.22**）完成：

- `pytest -q tests/harness tests/evals`：**264 passed**，59.71 秒，5 条既有 SDK 依赖弃用警告。日志：`var/upgrade-20261207/ws2-tests.log`。
- `ruff check src/loanreview/harness evals tests/harness tests/evals`：通过。日志：`var/upgrade-20261207/ws2-ruff.log`。
- 新增停止轨道、单上下文适配、计划/扫描及指标共 8 个模块的 mypy 检查通过，使用 `--follow-imports=silent --ignore-missing-imports`；SDK 未提供完整类型标记。日志：`var/upgrade-20261207/ws2-mypy.log`。
- 计划 CLI 实际生成 20 批次、126 案次、57 扫描页，返回 **2 / not_run**，未加载密钥或启动运行。
- 扫描入口计划报告保留 `pages_successful=null`、受理率 `null`；没有把未测写成失败率 100% 或通过率 0%。

回归包含：先失败再补实现的停止轨道与计划入口；真实 SDK 构建挂载；超时/轮数/缺用量/服务端失败；共享 SQLite 账本跨成员及工具费用；恢复不能重置预算；两种 Flow 并发上限使用真实 SDK engine；计划篡改或源码变化不能复用授权；明文密钥误填不会从 CLI 错误中回显；模型配置缺失不调用；OCR 用量不可信后不发下一页；无口径对照拒绝激活；畸形字段提交的拒收审计不会让评分器崩溃。

模型均为明确测试替身。264 项测试是本地接口与安全边界验证，不代表任何候选模型准确率，也不与历史 680 项测试或 20/20、6/6 脚本人审结果混用。

## 独立审查结论及剩余边界

1. SDK 原生 `TokenBudgetEvaluator` 只有单循环用量，不能替代共享账本。已保留原账本及请求前闸门；没有迁入额外 goal assessor 模型或模型自报完成承诺。Single/Flow 没有外层循环，明确移除不会生效的轨道，继续使用有界 ReAct 与宿主超时。
2. 统一入口的授权绑定公开计划完整内容，不只比较外部传入的摘要字段；任务列表篡改、材料或代码变化都会拒绝后续调用。运行报告按真实持久状态复核，`awaiting_human` 不计连续三次跑通。
3. 单上下文基线已实现：一个 DeepAgent、固定会话 ID 和连续上下文；每轮新建 Session 流包装。宿主固定阶段仅授权一个角色，移除旧工具并在服务端同案进程锁内二次验权。真实 SDK 人审 interrupt/resume、确认消费与草稿导出已经离线 provider 替身验证；没有 verifier/challenger，真实模型质量未测。
4. review_loop_rate 已可计算：实际失败票达到创建时上限或轮次超限的任务占比，分母只含已观测投票及上限的任务，重复投票不增加轮次；缺事件保持 null。这是循环风险代理，因果死锁率仍 null。真实 Team/Flow 的阈值选择未测。
5. 原生 WorkSwarm/JiuwenSwarm 只完成已列位置探查，未实机运行。通用 stdio 没有可信确认桥时，受保护操作仍拒绝。SDK smoke 不等同原生宿主验收。
6. 所有真实模型结果仍待授权运行：六角色、候选矩阵、dev20、E1–E6、57 页、消融、两案各三次。E6 初始人工 1 的历史脚本结果没有被改写成零。

机器可读摘要、报告及 SDK 源文件摘要见 `docs/delivery/evaluation-20261209.json`。本轮文件未提交，commit 待作者确认。

补充证据：single-context-e2e.log 为真实 MCP 子进程、合成 PDF 原文、实际字段和20项检查、真实 SDK 人审中断/恢复及草稿导出；模拟审核员逐项 OVERRIDE_FAIL。single-context-final.log 9项通过，single-context-last-tests.log 9项通过，campaign-last-tests.log 11项通过（与全套有重叠，不相加）。模型均为显式离线替身。

E1→E6 initial_manual_counts 只冻结审核员首次实际观察到且尚无裁决的草稿；缺观测为 null，累计队列不倒推初始数。Team 保留已有空 core.skill_use 防线，单上下文直接 DeepAgent 使用禁用动态发现的子类；本人 Skill 继续内联，文件/Shell 工具关闭。
