# 本地验证记录 · 2026-12-07

Python：`var/upgrade-20261207/.venv/bin/python`，实际 openJiuwen **0.1.22**。共享 `.venv` 未改。未配置/调用真实模型，未读取封存集、`.env` 密钥或任何答案；主仓库 Git index 未改变。

先建立断言：初次生态回归 7 项失败，明确缺少资产与截图排除；交付链新增断言复现 5 项失败（当前解释器、CI web job、白名单/扫描排除）。随后实现并验证：

```bash
PYTHONPATH=src:. var/upgrade-20261207/.venv/bin/python -m pytest \
  tests/ecosystem tests/unit/test_role_assets.py \
  tests/runtime/test_ci_configuration.py tests/runtime/test_package_delivery.py \
  tests/runtime/test_delivery_tools.py tests/runtime/test_final_security.py \
  tests/runtime/test_source_digest_baseline.py -q
PYTHONPATH=src:. var/upgrade-20261207/.venv/bin/python ecosystem/probes/run.py \
  --out var/ecosystem-20261207/frozen-probes.json
```

39 项定向回归通过；三个独立包另运行 7 项 unittest。探针六项的层级分别是：Swarm Skill 为实际 SDK 加载器/MockBackend 两分支；MCP 为真实 stdio 进程/客户端发现与调用；专家团为规范角色/包结构检查；严格确认是 SDK Rail 和内存假转账；金额、证据是脱离项目的纯脚本。每项 profile 和资产 SHA256 均在报告中。模型请求、真实转账、Hub 发布均为 0。

本轮 Ruff 与 `git diff --check` 通过。新增生态源码及交付脚本的 89 个文本首轮扫描未处理候选为 0；随后按 package_delivery.source_files 的全部 706 项白名单核验：704 个 UTF-8 文本、1 个二进制 PPT 未扫描内容、1 个已验证的基线配置。公开源码摘要和虚构测试值均按文件/检测器/值哈希/原行哈希逐条审读，新增31条，不使用目录忽略。最终报告在 `var/ecosystem-20261207/all-distributable-frozen.json`，已审候选489、未处理候选0；私有词表仍未验证。示例中的真实工具调用仅为 `field_spec(loan_contract)`，未伪称端到端业务审查。

交付链窄修：offline_acceptance 使用当前 sys.executable，保持隔离虚拟环境；源包白名单加入 Docker/Compose、deploy/.env.example、浏览器测试源码、生态资产及秘密扫描基线，排除运行截图/报告。CI 独立 web job 使用 Node22、npm ci/build、headless Chromium 和录制合成 e2e；配置回归通过，远程 CI 尚未执行。全量离线验收由根任务统一进行。

尚未验证：官方 agentichub CLI、JiuwenSwarm 原生安装/团队共享运行/严格确认依赖注入、原生一案到草稿、真实模型效果与市场发布。FIN-T50–52 保持未完成；FIN-T53–55 仅按各自本地独立示例验收完成，发布状态另记。所有提交仍待作者确认。

# 增量本地验证 · 2026-12-09

本节保留上文 12 月 7 日的历史结论，不把后续增加的能力改写为当时已经验证。实际解释器仍为 `var/upgrade-20261207/.venv/bin/python`，openJiuwen 0.1.22；真实模型调用 0，未接触封存材料、真值 JSON 或密钥，未发布。以下路径相对仓库根。

先写断言再实现：P1/P2 五项缺包/接口断言先失败；跨页候选、页脚误拼、grant 写盘失败、条件边界与超长单行问题分别由回归复现后修复。最终 `tests/ecosystem` **21 passed**，连同 `tests/unit/test_role_assets.py` 合跑 **29 passed**。新增独立条件包 2 项、读取器 1 项 unittest 通过；基础探针还执行原有三个独立包共 7 项 unittest。Ruff 与十包静态校验通过。

| 证据 | 实际层级与结果 | 不支持的结论 |
| --- | --- | --- |
| `var/ecosystem-20261209/delivery-base.json` | 六个 P0 profile 再运行通过：真实 SDK MockBackend 两分支、stdio 单角色、规范角色副本、独立 Rail/金额/引用脚本 | 不是六个真实模型任务，不是原生宿主运行 |
| `var/ecosystem-20261209/delivery-extended/report.json` · shared_roles | 实际启动六个固定角色 stdio 进程，共一 case/run、六 grant；角色裁剪、跨案、撤销、无确认 ASK 均按预期 | 不是模型完成审查/人审/草稿；原生可信确认桥仍缺失 |
| 同报告 · evidence_doc_reader | 整包复制到项目外，用 `-I` 且无业务 PYTHONPATH 启动；五个 MCP 工具、两页定位、字面引用与实际 Image 返回通过 | 不是文档真实性、签章真伪或语义判定 |
| 同报告 · local_ocr | 本机 Tesseract eng 实际转写自生成图片，保留坐标和置信度 | 单页冒烟不能代表中文扫描识别率 |
| 同报告 · credit_approval_conditions | 读取 dev-002 实际数字批复 PDF，保留原文、SHA256 和 `D01:L1.21`；跨页/复合/无编号用临时断言另测 | 无人工完整标注，条件召回率为 null；候选覆盖不等于全文已核验 |
| `var/ecosystem-20261209/native-validation.json` | CLI 不在 PATH，所列原生应用目录未检测到安装，返回 not_installed / exit 2 | 没有执行 agentichub validate、原生安装、市场发布 |

中文扫描 dev-001 的早期探针 `extended-03/report.json` 显示了实际 OCR 错字，保留原报告；它不作为可靠字段或条件标注。最终 dev 数字页方法探针没有掩盖该扫描质量缺口。扫描默认 needs_ocr，无可用本机语言库时返回 local_ocr_unavailable，不自动外发。四张最终页图已逐张查看，文字和页边界完整；这只是渲染检查，不是 OCR 准确率标注。

共享运行默认 mcp.json 使用已有 session；旧单角色模式另存 mcp.standalone.json。两个专家与六成员专家团均有真实固定角色连接器。prepare 写盘失败撤销本次能力；grant owner-only；每次调用复核实际绑定。没有人审桥的通用宿主继续拒绝敏感写入。项目可信 Harness/Web 是模型和人工定稿主入口。

独立读取器保留原始页码、行号、几何与源摘要；限制文件数、体积、页数、像素与 PDF 结构，拒绝符号链接、损坏和加密 PDF。单行超过 12000 字符明确拒绝文本窗口并提示看图，避免分页游标原地循环。模块导出 provenance 记录原生产文件与独立文件摘要，不把它描述为安全沙箱。

可复现命令（同名证据不覆盖，重跑换新路径）：

```bash
PYTHONPATH=src:. var/upgrade-20261207/.venv/bin/python ecosystem/build_assets.py
PYTHONPATH=src:. var/upgrade-20261207/.venv/bin/python ecosystem/validate.py
PYTHONPATH=src:. var/upgrade-20261207/.venv/bin/python -m pytest tests/ecosystem tests/unit/test_role_assets.py -q
PYTHONPATH=src:. var/upgrade-20261207/.venv/bin/python ecosystem/probes/run.py --out var/ecosystem-20261209/delivery-base.json
PYTHONPATH=src:. var/upgrade-20261207/.venv/bin/python ecosystem/probes/extended.py --out var/ecosystem-20261209/delivery-extended
PYTHONPATH=src:. var/upgrade-20261207/.venv/bin/python ecosystem/probes/native_validate.py --out var/ecosystem-20261209/native-validation.json
```

WS5 P1 三项与 P2 读取器的本地可审阅包、最小例子和回归已完成；原生安装/真实模型/市场验收不因此标完成。FIN-T50–52 的同案接线缺口已在本地适配层修复，原生一案到草稿仍未验。秘密扫描与最终源码快照由主任务统一执行；私有词表尚未核验，不沿用旧扫描数量来声称本轮全部通过。`THIRD_PARTY.md` 已用新版隔离环境重生成，filelock 3.32.7、openJiuwen 0.1.22。Git 索引保持初赛基线。
