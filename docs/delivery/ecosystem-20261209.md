# WS5 生态资产本地交付 · 2026-12-09

团队：奔向AGI。本次完成三个 P1 与一个 P2 的本地包、独立例子和回归，并修复 P0 MCP/专家团的共享运行接线。共十个源包在 `ecosystem/assets/`。这是一份本地可审阅交付，不是 Hub 发布或原生安装证明。

## 本次实现

| 资产 | 交付能力 | 验证与限制 |
| --- | --- | --- |
| credit-approval-conditions | SKILL、两份来源方法、标准库候选与覆盖 helper、独立测试 | 跨页保留、复合前提不机械拆分、无编号候选、原文/引用防篡改；实际读取 dev-002 PDF。无完整人工标注，召回率 null，空候选仍需通读 |
| loan-document-clerk | 当前规范 persona、lr-doc-clerk Skill、固定 doc_clerk MCP 配置 | 真实权限与共享运行接线验证；不声称模型录入正确率 |
| payment-purpose-reviewer | 当前规范 persona、lr-payment Skill、固定 payment_reviewer 配置 | 与录入员复用同案同 run，不能填字段或代替人审批；真实模型审查未验 |
| evidence-doc-reader | 独立通用 MCP，五个只读工具、PDF/图片、稳定页行、页图、字面引用、本地 OCR | 项目外 `-I` 启动成功，无 loanreview 导入；结构/资源/链接限制。扫描未知与 OCR 置信度保留，不做金融规则或签章鉴真 |
| loan-review-mcp / corporate-loan-review-team 增量 | 可信 host 一次 prepare，六份私有 grant，六个固定角色 serve；专家团成员全接同 session | 六个真实 stdio 子进程共享一 run/六 grant；跨案、撤销、未确认 ASK 拒绝。没有原生可信人审桥，不启用共享入口工具模型 |

`prepare --state-dir /absolute/new-state` 创建私有运行目录，实际 session 位于 `/absolute/new-state/session`。模型只使用经 host 裁剪的工具，不能拿角色字符串替代 grant。旧独立新 run 配置保留为 mcp.standalone.json，不能并启六份冒充共享团队。所有资产的公开元信息与使用例见各包 README；私有 grant、状态库、密钥、材料和答案不属于源包。

## 实际验证

- 环境：`var/upgrade-20261207/.venv/bin/python`，openJiuwen 0.1.22；未改共享旧虚拟环境。
- `tests/ecosystem` 21 passed；与角色资源合跑 29 passed。新增独立 unittest 3 项通过，原有三个包 7 项 unittest 在基础探针重跑通过。
- 十包静态校验与 Ruff 通过。关键缺包与安全边界先写失败断言，再实现修复。
- `var/ecosystem-20261209/delivery-base.json`：六 P0 profiles；真实 SDK 流程采用 MockBackend，报告明确模型调用 0。
- `var/ecosystem-20261209/delivery-extended/report.json`：真实六进程共享 run、独立五工具 MCP、英文扫描本机 OCR、dev-002 数字批复原文。报告带资产摘要和 profile，非模型质量成绩。
- `var/ecosystem-20261209/native-validation.json`：agentichub 未安装，原生宿主在已检查位置未发现。未读配置值，未自动安装/登录/发布。

中文 dev-001 扫描的早期实际 OCR 有错字，报告保留在 `extended-03/report.json`，未据此宣布可可靠抽取。最终数字批复例子用于验证条件方法，不能替代扫描评测。临时两页 PDF、数字批复页和扫描图片已渲染并逐张查看，无截断；仅作为页图冒烟证据。

## 复测与后续

运行命令集中在 `ecosystem/VALIDATION.md`；源包构建入口 `ecosystem/build_assets.py`，静态校验 `ecosystem/validate.py`，扩展探针 `ecosystem/probes/extended.py`。`native_validate.py` 默认只报告可用性；显式 `--execute` 也只会运行已安装 CLI 的本地 validate，不会下载或发布。

P1/P2 本地包范围已完成。尚缺原生 JiuwenSwarm 安装与市场操作、可信原生人审桥、真实模型行为、中文 OCR 质量评测，以及专家团一案到草稿的原生录屏。资产 validation.json 的这些标记仍为 false。无真实模型或人工标注分母，不填造效果数据。

本轮只维护生态目录、生态回归及交付文档；按主任务要求用新版环境重生成 THIRD_PARTY.md，filelock 3.32.7 与 openJiuwen 0.1.22 对齐。没有 Git add/commit/reset，没有修改共享任务表或秘密扫描基线，没有读取封存数据。最终源码扫描、私有词表核验和全量验收由主任务统一记录。
