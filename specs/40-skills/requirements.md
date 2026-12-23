# 40 Skill · 需求

## SKL-R1 角色 Skill
1. 每个角色恰有一个角色 Skill（`lr-*`），frontmatter 含 `name`、`description`、`version`、`allowed_tools`；`allowed_tools` 是该角色工具白名单的子集。
2. 每个 Skill 的 `SKILL.md` 正文 ≤ 6000 字符；更长的对照表放 `references/`。
3. Skill 只写方法与细则（顺序、判断要点、示例、说明写法），不写身份与边界（那些在角色卡）。
4. 每个 Skill 至少含一个完整的工具调用示例（参数 JSON 或返回后的处理方式）。
5. 每次修改 Skill 都应在末尾“变更记录”追加一行：版本、原因、评测指标变化。

## SKL-R2 Swarm Skill 团队技能包
1. `skills/loan-disbursement-review/` 应符合 openJiuwen Swarm Skill 规范：`SKILL.md`（`kind: team-skill`，roles ≥ 2，每个 role 有 id/purpose/skills/tools）、`roles/*.md`（每个 5 节）、`workflow.md`（Overview 含 mermaid、Detailed Steps、Acceptance Criteria）、`bind.md`（Resource Constraints、Behavioral Constraints、Failure Handling）、`dependencies.yaml`（skills 与 tools，每项 name/required/purpose）。
2. `roles/*.md` 与 `SKILL.md` 的 roles 段由脚本从角色卡生成，与角色卡不一致时 CI 失败。
3. 当在 WorkSwarm 团队模式中说“请使用 loan-disbursement-review 技能审核 <路径>”时，主审应按 roles 组建 6 名成员，成员名等于角色 id。

## SKL-R3 安装
1. `make install-skills` 应把 `skills/` 下 7 个目录复制到 `~/.jiuwenswarm/agent/workspace/skills/`（可用 `JIUWENSWARM_HOME` 覆盖），并校验每个 SKILL.md 含 name 与 description。
2. SDK 运行时应在团队构建前把同样 7 个目录复制到团队共享工作区的 `skills/`。

## SKL-R4 演进
1. Skill 自演进产生的经验保存在各 Skill 目录的 `evolutions.json`，保存前需人工批准（`auto_save=false`）。
2. 演进经验应能回写到仓库（`make pull-evolutions`），以 Git 提交记录可见。
