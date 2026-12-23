# WS5 十项本地生态资产候选

**2026-12-23 更新** 请先看 [AgenticHub 发行结构与复测](HUB_CHECK.md)。下文及各源码目录中的状态记录对应此前扁平开发结构。CLI 校验覆盖另行生成的十个发行目录，尚未向市场送审。

## 早期开发记录

这里是可审阅、可复测的六个 P0、三个 P1 和一个 P2 源包，尚未向 Hub 发布，也没有完成 JiuwenSwarm 原生安装、市场审核或真实模型验收。`validation.json` 的未验状态不能由本地静态检查替代。

| FIN 项目细化号 | 资产 | 本地入口 | 仍需完成 |
| --- | --- | --- | --- |
| FIN-T50 | loan-disbursement-review | 真实 SDK SwarmFlow + MockBackend 两分支 | 官方 CLI、原生校验、一案到草稿 |
| FIN-T51 | loan-review-mcp | 一次准备6 grant、6个固定角色stdio连接同一run | 原生安装、可信人审桥、模型运行 |
| FIN-T52 | corporate-loan-review-team | 六成员规范、每成员固定角色连接器、共享run接线 | 原生安装、真实模型运行/录屏 |
| FIN-T53 | strict-confirm-rail | SDK Rail + 独立假转账 | 原生宿主依赖注入适配 |
| FIN-T54 | cn-amount-date-check | 独立纯函数与测试 | 真实 Agent 使用效果未测 |
| FIN-T55 | evidence-grounded-extraction | 独立行号验证/拒收纠正示例 | 真实 Agent 使用效果未测 |
| WS5 P1 | credit-approval-conditions | 跨页/无编号/复合候选、dev真实原文及引用保护 | 原生安装、真实模型召回率未测 |
| WS5 P1 | loan-document-clerk | persona+Skill+固定doc_clerk连接器 | JiuwenSwarm成员安装未验 |
| WS5 P1 | payment-purpose-reviewer | persona+Skill+固定payment_reviewer连接器 | JiuwenSwarm成员安装未验 |
| WS5 P2 | evidence-doc-reader | 无业务包导入的独立MCP：PDF/图片/页图/引用、本机OCR | 原生安装、扫描质量评测未验 |

源包在 `assets/<name>/`，Skill 包根部是 SKILL.md，其余为参考官方元信息的裸 manifest 包。`build_assets.py` 从真实角色、工具 schema 与 Flow 生成副本，禁止手改生成副本。独立金额/证据/确认/条件脚本及通用文档读取器不依赖 `loanreview`；业务连接器、专家团、专家与业务流程仍需要完整项目源码及其资源。所有包包含本项目 Apache-2.0 LICENSE；源包未含任何凭据、材料或答案。

从项目根目录，使用已安装项目依赖、实际 SDK 为 0.1.22 的 Python：

```bash
PYTHONPATH=src:. python ecosystem/build_assets.py
PYTHONPATH=src:. python ecosystem/validate.py
PYTHONPATH=src:. python -m pytest tests/ecosystem tests/unit/test_role_assets.py -q
PYTHONPATH=src:. python ecosystem/probes/run.py --out var/ecosystem/local-probes.json
PYTHONPATH=src:. python ecosystem/probes/extended.py --out var/ecosystem/extended
PYTHONPATH=src:. python ecosystem/probes/native_validate.py --out var/ecosystem/native.json
```

基础探针 `run.py` 强制检查实际 SDK 版本，使用临时虚构材料，不读取 dev/test/truth、不读取 `.env`，不调用外部模型。报告记录源包 SHA256；已存在报告不覆盖。当前本机隔离 Python 路径为 `var/upgrade-20261207/.venv/bin/python`，这是本地验证路径，不写入分发包配置。

其中旧 `run.py` 只读临时虚构材料；`extended.py` 另读取显式 dev 批复PDF（默认 v2/dev-002）以验证方法，并在可用时显式调用本机Tesseract；它不读取test或真值JSON，不向云发送材料。通用读取器可整体复制到项目外运行，requirements.txt列出实测依赖，只有五个只读工具。

共享运行准备由可信host执行，入口在 `assets/loan-review-mcp/scripts/shared_runtime.py prepare`。默认mcp.json连接其已有session，每次调用校验真实grant，绝不从模型actor推断身份；连接失败不会另开run。`mcp.standalone.json`保留旧的单进程新run模式，只适合单角色。私有grant为0600，过期/撤销即拒绝，prepare写盘失败会撤销刚签发能力。此本地接线仍不提供通用原生宿主的人审侧信道，也不启用工具判定模型；真实模型和人工定稿使用项目可信Harness/Web主线。

可审阅不等于已发布：本地通过项写明运行层级；Hub CLI 不在当前环境，不能称 `agentichub validate` 已通过。请按文首发行说明转换目录后，在外层目录进行验证。上传、登录、审批和市场链接另行确认。正式打包前仍须源码保密扫描与私有词表核验。

元信息依据官方一次只读快照，详见 [SOURCES.md](SOURCES.md)。这些参考只定义包结构，不证明宿主能注入本项目的身份、同案运行或人审侧信道。
