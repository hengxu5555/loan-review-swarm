# 40 Skill · 任务

> 2026-11-03：实现、离线验证和外部验收的最新分项状态见 [本地交付说明](../../docs/17-local-delivery.md)。下列任务包含真实模型、原生宿主或质量门槛时，保留未勾选；代码存在或单元测试通过不等于整项验收完成。

- [ ] **SKL-T1 Skill 结构校验**
  - 文件：`scripts/check_skills.py`：frontmatter 必填项、正文 ≤ 6000 字符、`allowed_tools` ⊆ 角色白名单、含“变更记录”节
  - 测试：`tests/unit/test_skills_lint.py`
  - 验证：`make lint-skills`
  - 需求：SKL-R1.1、1.2、1.5

- [ ] **SKL-T2 Swarm Skill 生成与校验**
  - 文件：`scripts/build_swarm_skill.py`、`skills/loan-disbursement-review/roles/*.md`（生成）
  - 验证：`make check-skill`
  - 需求：SKL-R2.1、2.2

- [ ] **SKL-T3 安装脚本**
  - 文件：`scripts/install_skills.py`、`Makefile` 目标 `install-skills`、`src/loanreview/harness/skills_install.py`
  - 验证：`make install-skills` 后在 WorkSwarm「我的技能」中看到 7 个技能；SDK 冒烟中成员上下文含 Skill 索引
  - 需求：SKL-R3

- [ ] **SKL-T4 Skill 内容迭代**（与 AGT-T2~T7 同步进行）
  - 文件：`skills/lr-*/SKILL.md`、`references/*`
  - 方法：只依据 dev 集失败轨迹改 Skill；每次改动写变更记录
  - 验证：对应 `make eval-agent AGENT=<id>` 指标提升或持平

- [ ] **SKL-T5 演进回写**
  - 文件：`scripts/pull_evolutions.py`、`Makefile` 目标 `pull-evolutions`
  - 验证：在 WorkSwarm 中批准一条经验后执行，仓库出现对应 `evolutions.json` 与 diff 摘要
  - 需求：SKL-R4
