# [Bug]: 禁用系统操作时，已发现的 Skill 在 SkillTool 加载阶段访问空 operation

状态：**未发布的 issue 草稿**。没有 issue 编号、PR、维护者回复或合入记录。

## 现象与适用范围

我们在一个服务端业务审核团队中关闭文件工具和 Shell，希望保留宿主批准的角色方法。`SkillUseRail` 能发现本地 Skill，但 `SkillTool` 加载时返回 `'NoneType' object has no attribute 'fs'`。该组合的配置支持边界也希望维护者确认；这里不建议在关闭系统操作后隐式开放本地读取。

实际验证版本：PyPI **`openjiuwen==0.1.22`**，Python 3.11.15，macOS。另于 2026-12-07 核对并运行固定 develop 源码 `585bc7bc02f9cae1fe8b3819106ec8ed2b76b106`：相同失败。GitHub 与 AtomGit develop 当时指向同一 revision，不能据此声称后续 develop 一直存在该问题。

固定源码：[SkillTool 加载位置](https://github.com/openJiuwen-ai/agent-core/blob/585bc7bc02f9cae1fe8b3819106ec8ed2b76b106/openjiuwen/harness/tools/skills/skill_tool.py#L403)、[SkillUseRail](https://github.com/openJiuwen-ai/agent-core/blob/585bc7bc02f9cae1fe8b3819106ec8ed2b76b106/openjiuwen/harness/rails/skills/skill_use_rail.py)。

## 最小复现

只依赖公开 SDK。下面的临时 Skill 是合成文本，没有业务材料或模型请求。为单独观察 Skill 问题，先安装 observability extra，避免另一个导入问题遮蔽结果。

```bash
uv venv --python 3.11 /tmp/jiuwen-skill-repro
uv pip install --python /tmp/jiuwen-skill-repro/bin/python 'openjiuwen[observability]==0.1.22'
/tmp/jiuwen-skill-repro/bin/python reproduce.py skill
```

附件为 `spikes/community/reproduce.py`，核心调用为：

```python
from openjiuwen.harness.rails.skills.skill_use_rail import SkillUseRail
from openjiuwen.harness.tools.skills.skill_tool import SkillTool

rail = SkillUseRail(skills_dir=[temporary_skill_root], include_tools=False,
                    enabled_skills=["synthetic-skill"])
await rail.reload_skills()
result = await SkillTool(rail.sys_operation, lambda session=None: rail.skills).invoke(
    {"skill_name": "synthetic-skill"}
)
```

实际输出的关键字段：

```json
{"discovered":["synthetic-skill"],"operation_is_none":true,"success":false,"error":"'NoneType' object has no attribute 'fs'"}
```

预期希望提供一个显式的只读方法加载途径，或者在配置阶段给出明确的不支持提示。现状是成功发现后，在运行时得到内部空对象异常。

## 可审阅的最小候选

`patches/0001-readonly-skill-snapshot.patch` 提议给内部 `SkillTool` 增加宿主传入的 `readonly_skill_contents`，仅在 `operation is None` 时使用：

- 默认不读取任何文件，未提供快照则明确失败。
- 只接受当前 enabled Skill 的精确 `SKILL.md` 正文；不开放 references、scripts 或任意相对路径。
- 构造时复制快照，禁用目录遍历；已绑定 SysOperation 的现有路径不变。
- 模型无法通过工具参数新增快照、指定目录或重新启用系统操作。

这是**设计讨论用的最小补丁**，尚未将参数接入 `SkillUseRail` / `DeepAgentConfig` 装配，也未建议立即合并。维护者若接受，应按现有 config/spec 装配机制补齐公开配置、权限说明与文档；不向 `create_deep_agent` 堆新参数。项目当前生产路径继续采用同角色正文内联，没有采用本候选。

定向测试覆盖：快照加载零文件读取、宿主输入后续变化隔离、路径穿越/绝对路径/资源文件拒绝、未授权或已撤销 Skill 拒绝、原 backend 路径保持。固定 develop 源码加候选模块，与 OTLP 候选合计 8 项通过；未运行上游完整测试集。

## 重复问题检索与发布边界

2026-12-07 初步检索了 GitHub 镜像 issue/PR；[#379](https://github.com/openJiuwen-ai/agent-core/issues/379) 讨论已安装路径可发现性，[#1745](https://github.com/openJiuwen-ai/agent-core/issues/1745) 讨论 SkillUseRail 文档可发现性，问题范围不同。发布前应在 AtomGit 再查最新记录，有对应问题就补充原记录。当前没有发布或创建重复 PR。
