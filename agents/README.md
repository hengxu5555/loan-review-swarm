# 六角色资产与静态验证

当前主线以 `agents/roles/*.md` 为身份、职责与 MCP 权限的单一来源，以
`agents/protocol.md` 为任务、消息与人工确认协议。六角色共享 25 个不同的业务工具，
每个角色只绑定一个方法 Skill；加上 `loan-disbursement-review` 团队包，共七个当前包。

| 角色 | 方法 Skill | 模型别名 | MCP 工具数 |
|---|---|---|---|
| chief_reviewer | lr-chief | main | 13 |
| doc_clerk | lr-doc-clerk | reader | 8 |
| condition_analyst | lr-condition | main | 13 |
| completeness_reviewer | lr-completeness | main | 11 |
| contract_reviewer | lr-contract | main | 13 |
| payment_reviewer | lr-payment | main | 12 |

`harness.roles.load_all()` 检查身份、章节顺序、正文长度与唯一主审。
`load_task_graph()` 从 `lr-chief/SKILL.md` 的 JSON 读取任务图；运行时无需维护第二份图。
SDK 默认提示词由角色卡与协议组成。若 SDK 的原生 Skill 加载能力不可用，运行时可显式传
`build_prompt(..., inline_skill=True)`，附加该角色自己的方法正文；这不表示原生 SkillTool
或 Skill 经验学习已可用。运行时探针结果与限制由 `spikes/` 和运行说明记录。

修改角色卡或协议后，运行：

```sh
make build-skill
make lint-skills
make check-skill
uv run pytest tests/unit/test_role_assets.py -q
make trace
```

生成脚本只更新团队包内的六个 `roles/*.md`、`SKILL.md` 的 roles 段与协议副本。
`--check` 比较这些内容，不写文件。结构校验检查方法权限、示例 JSON、正文长度、版本、
变更记录、团队包五节、工作流、约束和依赖。

`docs/requirements-trace.md` 是测试 docstring 与评测场景 `req` 的索引。挂接不表示测试已通过、
模型达到准确率要求或 WorkSwarm 已验收。此流程只做本地静态验证，不调用模型，不读取
`data/test`，不安装 WorkSwarm，也不写用户全局 Skill 目录。

旧 17 工具调试链的规范保存在 `legacy/skills-17-tools/`；旧目录 `skills/lr-conditions/`
保留给兼容引用，新六角色使用单数 `lr-condition`。安装或打包当前 Skill 时应按角色卡列出的
六个包加团队包选择，不应把 `skills/` 中的兼容目录一起复制。

安全适配保留了原文来源、字段不确定性、条件映射验证和人工队列。签章检测只说明可见性；
复核失败升级不冒充成功；已升级但仍保持 fail 的阻断项也要进入待裁决清单。
这些约束仍需工具端强制执行，角色文档不能代替服务端护栏。
