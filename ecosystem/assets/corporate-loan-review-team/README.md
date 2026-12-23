# 对公放款审核专家团

六名成员：leader 对应 chief_reviewer，另有 doc-clerk、condition-analyst、completeness-reviewer、contract-reviewer、payment-reviewer。包内各成员 persona、Skill 和能力标签是本项目规范副本；manifest 的目录名称与 loanreview_role 身份映射明确。

输入：可信宿主创建的一案一 run、六份角色凭据、材料和模型配置。目标输出是完整检查覆盖的草稿和人工待办；当前本地探针验证连接与权限，不声称完成真实模型审查。主审不能替他人填字段或执行其规则，也不能替人批准。

依赖：loan-disbursement-review、lr 连接器、完整 loan-review-swarm 源码和 openJiuwen 0.1.22。六个 `agents/*/manifest.json` 均含固定角色连接器，共同读取负责人事先创建的 session；实际同案六进程 stdio 已验证。此接口是项目本地 host 适配，不是虚构的 SDK 方法或已验证的原生宿主能力。

安装准备：保留目录结构，在已安装官方 CLI 的环境执行 `agentichub validate <本目录>`；专家团市场安装→使用→草稿录屏尚未执行。参照 lr 连接器 README，先用 `shared_runtime.py prepare` 创建新 session，再给所有成员同一个 `LR_SESSION_DIR`。不能为每成员新开 case/run。原生宿主若无法使用此固定角色接线，应停止而非降级为无身份工具。

本地探针：`PYTHONPATH=src:. python ecosystem/probes/extended.py --out var/ecosystem/new-extended` 会启动六个固定角色 stdio 进程，验证同一 case/run、角色工具集、跨案拒绝、未确认 ASK 拒绝和撤销生效。它不声称本专家团已在 JiuwenSwarm 运行。真实团队入口仍是 `loanreview.harness.run_case.run_case`，模型未配置返回 not_configured。
