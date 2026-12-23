# 00 智能体系统 · 任务

> 2026-11-03：实现、离线验证和外部验收的最新分项状态见 [本地交付说明](../../docs/17-local-delivery.md)。下列任务包含真实模型、原生宿主或质量门槛时，保留未勾选；代码存在或单元测试通过不等于整项验收完成。

- [ ] **SYS-T1 仓库脚手架**
  - 文件：`pyproject.toml`、`Makefile`、`.env.example`、`.gitignore`、`LICENSE`、`.pre-commit-config.yaml`、`src/loanreview/config.py`
  - 测试：`tests/unit/test_config.py`：缺少 `LR_HOME` 时报出变量名
  - 验证：`uv sync && make test`
  - 需求：SYS-R4.1

- [ ] **SYS-T2 禁用词与密钥钩子**
  - 文件：`scripts/check_forbidden.py`（读取本地 `~/.config/loanreview/forbidden_terms.txt`，不入库；逐行检查暂存文件是否包含其中任一词）、`.pre-commit-config.yaml`（接入该脚本与 detect-secrets）
  - 测试：`tests/unit/test_forbidden.py`
  - 验证：故意写入一个禁用词提交，钩子拦截
  - 需求：宪章 5.5

- [ ] **SYS-T3 需求追溯脚本**
  - 文件：`scripts/trace.py`：扫描 `specs/**/requirements.md` 中的编号与 `tests/**`、`evals/cases/**` 中 docstring/`req:` 字段，输出未覆盖列表
  - 验证：`python scripts/trace.py` 输出 Markdown 表
  - 需求：README“可追溯”

- [ ] **SYS-T4 AGENTS.md 定稿**
  - 文件：`AGENTS.md`（已给出初稿，随实现更新命令与目录）
  - 验证：人工阅读
