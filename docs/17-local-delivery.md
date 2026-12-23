# 本地交付与外部验收边界

本轮只完成可在现有工作区验证的开发，不自动安装应用、不改用户全局配置、不提交或发布。

## 2026-11-04 新增实现

| 范围 | 本轮结果 | 验收边界 |
|---|---|---|
| 业务背景 | 各评测入口载入独立支付门槛、发票后补许可与历史登记，记录背景摘要 | 不从字段答案补业务事实；冲突拒绝，运行开始后不再覆盖 |
| 工具模型配置 | SDK 宿主按白名单将 judge/VLM、OCR、阈值与预算传给 MCP，父子配置一致 | 默认关闭；本地仅用 MockTransport 验证，无外部模型调用 |
| 中断记账 | Team、Flow、单角色、演进及最终入口保留已观测用量/轨迹/状态 | 不能借旧目录或其他数据库运行充作本次证据 |
| 人审闭环 | `scripted_v2_review` 完成 dev 20/20、演进 6/6 最终结论匹配 | 使用理想字段、独立数字视图和模拟人审；不计抽取、OCR 或模型成绩 |
| 演进差距 | E5 无口径误放；E1–E6 初始人工数均为 1 | E6 零人工未达，演进门槛退出 1；原 L1 与标注不改 |
| 口径授权与预览 | 未授权沉淀的裁决不能提案、保存或激活；新提案返回只读历史影响预览 | 最多 100 案、跨案只返回汇总；已有样本不能证明未覆盖情形安全 |
| 最终执行入口 | 连接一次性守卫、冻结源码、独立加载器、十案执行和报告 | 77 项临时合成测试；真实封存集未打开，日期门槛仍为 2026-12-19 |
| 本地启动与交付 | 新增显式源码启动器；完整源码 ZIP 验证角色/Skill/字段资源可用 | 不依赖本机 editable `.pth`；普通 wheel 尚不支持完整资源部署 |

可携带证据见 `docs/delivery/scripted-v2-summary-20261104.json` 和 `docs/delivery/final-local-summary-20261104.json`。运行方式见 [本地配置说明](19-runtime-configuration.md)，一次性评测见 [最终入口说明](18-final-evaluation.md)。

最终代码验收命令为 `.venv/bin/python scripts/offline_acceptance.py --out var/acceptance-20261104-final`：13 步全部通过，680 项测试通过，0 失败、错误和跳过，pytest 约 92 秒，5 条第三方弃用警告。验收摘要见 `docs/delivery/acceptance-20261104.json`；首轮 671 项结果单独保留在 `var/acceptance-20261104`，没有用首轮结果替代最后修复后的验证。两轮均关闭外部模型。

## 离线验收

```bash
.venv/bin/python scripts/offline_acceptance.py --out /tmp/loanreview-acceptance-new
```

输出目录必须不存在。脚本使用现有锁定虚拟环境，不安装依赖；显式关闭模型请求，将状态库和报告放在该目录。步骤包括静态检查、测试、七包校验、配置检查、六角色真实工具闭环、dev 基线与交付清单。`--dry-run` 仅打印计划；干净 CI 中可显式加 `--prepare-data` 生成旧版及 `data/v2` 的 dev/evolution。该选项会重建对应合成目录，默认不执行。

默认步骤也核对 v2 的生成证据、manifest/PDF 摘要和真实页数，并运行新版结果与过程 grader 的静态 fixture 测试。`scripts/check_generation.py` 不打开答案文件；2026-11-03 实测 309 项清单/材料摘要一致，对应 26 案、283 份 PDF、307 页、57 扫描页（18.57%）。结果见 `docs/delivery/v2-generation-verified.json`；生成器双输出 439 个产物摘要一致的记录另见 `datagen/evidence/v2-generation.json`。这些是材料完整性与评测器校验，不是模型质量或规则上限达标证明。

使用 `--prepare-data` 时，会在当前环境生成一份临时独立副本，与首次生成结果比对摘要；当前环境的生成证据与摘要输出到验收目录，再交给材料检查器核对。没有用 macOS 的固定 PDF 摘要认证 Linux 新生成材料。默认不重建时则严格对照仓库现有基准摘要，不自动更新基准以消除差异。

`acceptance.json` 的 `local_checks_passed` 仅代表列出的本地步骤通过，另有 `quality_acceptance=not_certified_by_local_checks`。新版 L1 确定性上限仍需根据独立报告逐项对照规格；未达标指标保留为差距，不因测试进程退出码为零而宣布质量验收通过。真实模型质量、WorkSwarm、公司许可、私有词表、视频和远程 CI 均单列为未验证。评测 profile 与模拟者身份保留在各报告内，不混算。

2026-11-04 已连接最终评测 loader/schema/runner、源码包逐文件冻结校验和十案隔离执行。默认 `make eval-final` 返回 `not_run`；提前显式执行返回 `before_freeze`，均不打开材料或创建标记。冻结日期为 2026-12-19（Asia/Shanghai），届时仍需审核人、明确确认、源码摘要及四模型配置。领取 `.opened` 后的失败、取消和并发均不得重试，标记不会自动删除；异常中已发生的用量保留。77 项守卫、加载、源码冻结和执行器测试只使用临时合成目录，实际封存集始终未打开。细节见 [最终评测执行入口](18-final-evaluation.md)。

`.github/workflows/ci.yml` 已提供相同本地检查计划，使用锁文件和只读仓库权限；没有推送或运行托管 CI，也没有声称十分钟门槛已满足。

## 敏感信息检查

`scripts/check_forbidden.py` 使用 `--terms` / `LR_FORBIDDEN_TERMS` 指定的本地名单，默认位置为 `~/.config/loanreview/forbidden_terms.txt`。名单不应入库。缺失或为空返回退出码 2，状态为 `not_verified`。默认检查 Git 暂存文本；无 Git 元数据时可显式传文件名。命中仅输出行号和词条编号，不输出名单内容或完整命中行。非文本文件明确列为未扫描，PDF/PPT 画面仍须人工复核。

`.pre-commit-config.yaml` 包含 Ruff、detect-secrets 和本地词表钩子。钩子配置存在不等于已安装到用户 Git；本轮仅在临时测试仓库验证暂存区拦截。

`loanreview.security.redaction.redact` 递归处理字典、列表和元组，隐藏敏感键值、显式传入的秘密、常见 bearer/API key 文本；循环和未知对象不转成可能泄密的 repr。调用方继续采用运行轨迹白名单，不能依赖脱敏替代最小采集。

## 演示目录

使用 `scripts/demo_workspace.py create --name <名称>` 在本仓库 `var/demos/` 创建带 manifest 的隔离目录。重置须给出相同 ID，默认预览，仅清理登记的演示子目录；任意 `LR_HOME`、越界名称、符号链接、未知内容和不匹配清单均拒绝。详见 `deploy/demo/checklist.md`。

## 本机 WorkSwarm 探查

2026-11-03 实际只读探查见 `docs/delivery/workswarm-probe.json`：应用目录和 PATH 未检测到 WorkSwarm/jiuwenswarm，四个常见配置目录均不存在。此结论限定于已检查位置；没有全盘搜索，也没有读取任何配置凭据值。

已安装 openJiuwen 版本为 `0.1.19.post2`。本机发行包的 `harness/security/permission_engine/models.py` 包含 `PermissionLevel` 与 `PermissionConfirmResponse`，支持 ask/deny 和确认响应字段；这是 SDK 结构证据，不能证明 WorkSwarm 的 YAML 根结构、团队配置或点击确认回调。

当前可信确认桥位于本项目 SDK 宿主，绑定真实交互编号、原始调用参数、资源版本、案件及运行。通用 stdio 无该侧信道，三个高影响工具继续拒绝。仅配置 `ask` 或由模型报告“已批准”不能替代服务端凭据。原生宿主适配须先证明能够提供准确的确认上下文，不能把签发器暴露为模型工具。

## 开源材料

`THIRD_PARTY.md` 从 uv.lock 生成全部 Python 锁定条目和 Web 直接依赖，许可证依据本机同版本发行包元数据，缺失项不猜测。`NOTICE` 保留权属与许可边界；`count_loc.py` 输出有明确定义的目录行数及声明分类，`authorship_verified=false`、`competition_ratio_certified=false`。没有将“未登记第三方源码”当成原创比例认证。

技术报告保留待人工填写的既有项目申报、公司许可与模型声明，不填虚构签署或审批事实。

## 可携带源码包

最终代码稳定后运行：

```bash
.venv/bin/python scripts/package_delivery.py --out var/delivery-source-new
```

输出目录必须不存在。脚本从显式目录/文件白名单生成 `loan-review-swarm-source.zip`，内含 `DELIVERY_MANIFEST.json`，目录内另有同内容 `manifest.json` 和 ZIP/manifest 的 SHA256。排序、ZIP 时间和权限固定；同一文件内容的两次打包字节一致，已在隔离 fixture 验证。

源码包包含锁文件、生成器、规格、角色和 Skill、测试、报告与可编辑 PPT；不包含实际 `.env`、状态库、依赖目录、运行日志/评测运行报告或任何数据集。唯一 `.env.example` 是显式列入的配置模板。旧版和 v2 的合成 dev/evolution 可按文档重新生成。禁止链接文件/目录进入源码包；没有把“白名单打包完成”当作私有禁用词、人审标签、权属或 WorkSwarm 原生验收通过，也不会自动上传。

## 2026-11-03 历史实现与证据对照

| 范围 | 已实现与本地验证 | 仍缺证明或实际差距 |
|---|---|---|
| 静态与工具场景 | 全目录 Ruff 通过；核心 24 文件 mypy 通过；25 工具共 50 场景 schema、权限、参数和无答案泄露检查通过 | 场景静态有效不等于模型工具选择准确率 |
| 交付边界 | 5 项交付、4 项材料完整性、2 项打包测试通过；真实 309 项材料摘要与页数核验一致 | 私有禁用词名单与真实权属声明缺失，不能认证敏感内容或原创占比 |
| 方法经验 | 11 项真实 SDK 替身模型测试；录入员来源限定同运行字段受理/拒收账本，草案等待人批 | 真实模型建议质量未测；没有已学到业务经验的成果声明 |
| SwarmFlow 备选编排 | 已接实际 SDK backend；27 项离线测试覆盖角色路由、工具、预算、人工与草稿输出 | 外部模型调用为 0；无 verifier/challenger，草稿保留 `awaiting_human`，不能冒充 Team 验收 |
| VLM OCR | 显式配置、图片与严格坐标 schema、缓存、用量接口；12 项 MockTransport 测试通过 | 未做真实视觉模型识别；模拟签章只检查可见性，不鉴真 |
| 新版 L1 | 20 案 dev 结论准确率 75%，6 案 evolution 为 0%；两组 BLOCKER 误放行均为 0 | 对照的是人工裁决后的最终真值，当前为人工裁决前保守规则；未达 100% 不能宣布质量门槛或全规格完成 |
| 最终评测守卫 | 12 项临时合成 fixture 验证日期/配置/并发/失败不可重试 | CLI 只防误开，未接正式最终 runner/schema；始终明示 `not_available`，未打开封存集 |
| 本地全量验收 | 13 步骤全部通过；575 项测试通过，0 失败/错误/跳过；pytest 约 70 秒 | 5 条第三方弃用警告；测试全绿不替代真实模型、质量门槛、原生宿主及人的签署 |
| 原生宿主与发布 | SDK 控制与可信确认路径有本地回归；只读探查报告已保留 | WorkSwarm 未在已检查位置检测到；原生安装、远程 CI、视频两次彩排未验收 |

50 场景证据为 `docs/delivery/tool-choice-schema.json`。L1 摘要见 `docs/delivery/l1-local-summary.json`，保留来源报告路径、分母和未测项，不包含状态库或原文。L1 的理想事实输入不能计作抽取效果；缺少真实人工说明标注时，说明质量指标继续保持未知。

本轮完整命令 `.venv/bin/python scripts/offline_acceptance.py --out var/acceptance-20261103` 一次通过，结果摘要已复制至 `docs/delivery/acceptance-20261103.json`。25 工具真实闭环及六角色契约摘要见 `docs/delivery/mcp-summary.json`：11 份合成材料、90 个受理字段、12 项显式脚本裁决、14 次脚本确认，导出 Markdown/HTML；其 `scripted_roles_real_tools` profile 不代表模型自主审核或真实业务审批。原数据库、原文、导出正文与运行日志均没有复制进交付摘要。

旧工作台 `npm run build` 另由主任务验证通过，仅作为上一版调试资产的构建证据，不计作当前 MCP 主线产品验收。
