# 70 运行时与交付 · 任务

> 2026-11-03：实现、离线验证和外部验收的最新分项状态见 [本地交付说明](../../docs/17-local-delivery.md)。下列任务包含真实模型、原生宿主或质量门槛时，保留未勾选；代码存在或单元测试通过不等于整项验收完成。

## 本地实现证据（2026-11-03）

下表区分代码已实现、本地测试与仍待外部证据；原任务复合验收条件未全部满足时保留未勾选，避免将文件存在当作验收通过。

| 任务 | 已实现 / 本地验证 | 尚未验证 |
|---|---|---|
| RT-T1 | 显式目的地的安全安装/备份与配置检查，见 `scripts/install_skills.py`、`tests/unit/test_skill_install.py` | 本机未检测到原生 WorkSwarm；一句话发起及安装路径待实测 |
| RT-T2 | 递归脱敏、Ruff/detect-secrets/私有词表钩子；`tests/runtime/test_delivery_tools.py` 验证暂存区及缺词表拒绝 | 用户私有名单缺失，实际名单扫描未验证；钩子未写用户全局配置 |
| RT-T3 | 可选项不据配置宣称已接入 | 本机 Langfuse 调用链未演示 |
| RT-T4 | `.github/workflows/ci.yml`、隔离离线脚本、v2 生成材料检查与静态 grader fixture | 未推送远程 CI；耗时门槛未验证；真实质量门槛不能由退出码代替 |
| RT-T5 | NOTICE/依赖清单/来源统计生成器与本地 `check_oss` | 权属、原创占比、公司许可需负责人提供证据；行数分类不构成认证 |
| RT-T6 | 分镜/清单/仅隔离目录的 manifest 重置，边界测试通过 | 未录原生确认弹窗视频，未完成两次限时彩排 |
| RT-T7 | `docs/report.md`、6 页可编辑 `docs/presentation/loan-review-local-delivery.pptx`，本地结构和字体校验 | 最终全量结果以验收 JSON 为准；真实模型与人工声明待补 |

交付检查说明：`docs/17-local-delivery.md`。v2 的独立材料摘要/页数结果：`docs/delivery/v2-generation-verified.json`；可复现验收入口：`scripts/offline_acceptance.py`。

## 原任务清单

- [ ] **RT-T1 安装脚本与配置检查**
  - 文件：`scripts/install_skills.py`、`mcp_server/__main__.py --check`、Makefile 目标 `install`、`install-skills`、`install-mcp`
  - 测试：`tests/unit/test_install_skills.py`（临时目录作 WorkSwarm 工作区：首次安装、重复安装备份、缺失 Skill 报错）；`tests/unit/test_mcp_check.py`
  - 依赖：ORC-T1（S1 安装路径）、ORC-T9
  - 需求：RT-R1

- [ ] **RT-T2 密钥过滤与预提交钩子**
  - 文件：`.pre-commit-config.yaml`（ruff、detect-secrets、禁用词钩子）、`harness/trajectory.py::redact`
  - 测试：`tests/unit/test_redact.py`：键名含 key/token/secret 的值被替换为 `***`
  - 需求：RT-R2

- [ ] **RT-T3 可选链路追踪**
  - 文件：`deploy/observability/docker-compose.yaml`、`harness/team_spec.py`（`LR_TRACING=1` 时给每个成员加 `core.observability` 轨道）
  - 验证：本机 Langfuse 中看到一笔案件的成员与工具调用链
  - 需求：（加分项，无硬性需求）

- [ ] **RT-T4 CI**
  - 文件：`.github/workflows/ci.yml`、`evals/cache/judge_dev.jsonl`（判定器缓存，`make eval-rules` 生成）
  - 验证：推送后 CI 全绿，耗时 < 10 分钟
  - 需求：RT-R5

- [ ] **RT-T5 开源打包**
  - 文件：`LICENSE`、`NOTICE`、`THIRD_PARTY.md`、`scripts/gen_third_party.py`、`scripts/count_loc.py`、`README.md`（7 节）、Makefile 目标 `check-oss`
  - 验证：`make check-oss` 通过；`count_loc.py` 输出自写代码行数与第三方占比
  - 需求：RT-R4.1–4.2

- [ ] **RT-T6 演示与录制**
  - 文件：`deploy/demo/script.md`（design.md §5 的分镜与台词）、`deploy/demo/checklist.md`、`deploy/demo/reset.sh`（清空 LR_HOME、重新生成演示案件）
  - 验证：按清单彩排 2 次，总时长 ≤ 3 分钟
  - 需求：RT-R3

- [ ] **RT-T7 技术报告与 PPT**
  - 文件：`docs/report.md`（架构、智能体设计、评测、合规声明、生态清单、局限与后续）
  - 素材：最终评测报告、`count_loc.py` 输出、架构图（`specs/00-agent-system/design.md` 中的 mermaid 导出）
  - 需求：RT-R4.3
