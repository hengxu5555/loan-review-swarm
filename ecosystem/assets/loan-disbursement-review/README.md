# 放款审核 Swarm Skill

输入：经可信宿主授权的合成材料目录、审核日期与同案同 run 的六角色权限。输出：带字段证据和规则结论的意见书草稿及待人工项，不能用模型声明代替规则或定稿。

依赖：完整 loan-review-swarm 源码与锁定依赖（openjiuwen 0.1.22）、lr 25 工具服务、包内 references/skills 的六个角色方法。`roles/`、workflow.md、bind.md、dependencies.yaml 来自本项目规范；scripts/workflow.py 与真实 Flow 字节一致，是 SDK 加载脚本，不是直接 `python workflow.py` 的业务程序。

安装准备：复制整个本目录，保留名 loan-disbursement-review；在已配置官方 CLI 的环境执行 `agentichub validate <本目录>`。CLI/native 尚未运行；没有安装指令会自动向市场发布。

本地流程示例：项目根执行 `PYTHONPATH=src:. python ecosystem/probes/run.py --out var/ecosystem/new-report.json`。探针用 SDK `run_workflow(..., backend=MockBackend(...), strict=True)` 跑无待办和脚本人审分支，模型与业务工具调用均为 0。真实模型入口复用 `loanreview.harness.flow_runner.run_flow` 或主线 `run_case`，配置和执行需由可信宿主显式提供。

当前未验证：JiuwenSwarm `/teamskills validate`、真实模型一案到草稿、原生人审桥。不得把 MockBackend 的字符串 report_path 当成真实导出报告。团队运行仍以 `agents/roles` 为权限来源，包装内副本仅为分发，修订后需重新生成。
