# WS6 社区贡献审阅包（未发布）

2026-12-07 本地准备。没有提交 Git、修改 index、push、发布 issue/PR、调用外部模型或读取封存材料。生产 Harness 没有采用这里的 SDK 补丁。

| 材料 | 状态 |
| --- | --- |
| [Skill 加载 issue](issue-skill-readonly.md) | PyPI 0.1.22 与固定 develop 均真实复现；显式只读快照补丁为设计讨论候选，尚未接通完整 Rail/config 装配 |
| [OTLP 可选依赖 issue](issue-optional-otlp.md) | 两版本真实无 exporter 环境复现；lazy import 候选有前后对照 |
| [中文角色 MCP 实践](role-scoped-mcp-guide.md)、[PR 正文](pr-role-scoped-mcp.md) | 离线示例已验证；未声明真实模型或原生宿主联调成功 |
| [补丁 1](patches/0001-readonly-skill-snapshot.patch)、[补丁 2](patches/0002-lazy-otlp-codec-import.patch) | 标准 unified diff，基于固定上游源码；未写入安装环境 |
| [上游证据](upstream-evidence.json) | 固定 revision、公开源码 URL/哈希、归档 SHA256 |

## 上游核验

官方 [GitHub commit](https://github.com/openJiuwen-ai/agent-core/commit/585bc7bc02f9cae1fe8b3819106ec8ed2b76b106) 与 [AtomGit commit](https://gitcode.com/openJiuwen/agent-core/commit/585bc7bc02f9cae1fe8b3819106ec8ed2b76b106) 一致，提交时间为 2026-12-07 13:22:29 UTC。已检查完整固定源码归档，不把浮动 `develop` 当永久证据。

读取了官方贡献指南、仓库和相关模块 AGENTS、代码及相邻测试，按官方中文 issue 结构准备正文。本文是下游仓库内的候选审阅材料，不是已提交的上游 D/F/B 文档资产；不生成作者身份、维护者批准或 CLA 记录。官方流程要求在 AtomGit 提交、面向 develop、作者邮箱受 CLA 覆盖，实际外部动作留待作者另行决定。

初步检索结果位于本地 `var/community-20261207/duplicate-search.json`。没有发现与这两个最小复现完全一致的记录，但这不是全面无重复的保证。发布前须重新核对当时最新源码与 AtomGit issue/PR；若已修复，就补充说明或关闭草稿，不另提重复修复。

## 实际验证

| 运行 | 观察 |
| --- | --- |
| PyPI `openjiuwen==0.1.22`，原 Skill 探针 | 已发现 Skill；`operation=None`；加载失败 `None.fs` |
| 固定 develop 全源码 + 0.1.22 安装环境依赖，原 Skill 探针 | 相同失败；日志记录实际 `openjiuwen.__file__` 指向固定源码归档 |
| 全新无 exporter 环境，仅安装 0.1.22，导入 TeamAgentSpec | 失败，缺 `opentelemetry.exporter` |
| 上述环境加载固定 develop 全源码 | 相同导入失败 |
| 两版本分别显式载入 lazy codec 候选 | 基础团队导入成功；实际编码仍报明确缺 extra，不静默丢数据 |
| 固定 develop 全源码 + 两个候选模块定向 pytest | **8 passed**；已安装 exporter 时两条编码路径输出一致，Skill 的边界与已有 backend 路径通过 |
| 角色 MCP 文档示例，真实 0.1.22 callback framework | **1 passed**；双 run、角色、端点、序列化检查，无网络调用 |
| 固定 develop 下合跑候选与文档示例 | **9 passed**；补丁由 hash 校验归档重新生成，两个 diff 均逐字节一致 |

完整上游测试集、真实模型、原生 JiuwenSwarm、生产 MCP 服务端鉴权部署均未在此审阅包中验证。Skill 候选的全装配 API 仍待维护者设计意见。最初用 develop 单个 Skill 文件混搭 0.1.22 其余源码时，因新归因函数缺失而有 2 项失败；随后改为完整固定 develop 源码再测，8 项通过。这个中间失败保留在原始日志，未当作补丁通过证据。

原始日志位于 `var/community-20261207/`：`develop-skill-before.log`、`no-exporter-before.log`、`no-exporter-after.log`、`develop-no-exporter-before.log`、`develop-no-exporter-after.log`、`develop-candidate-tests.log`、`role-example-tests.log`。这些目录不应整包发布。

## 重跑命令

脚本只操作新建隔离目录、合成临时 Skill 与明确指定的源码副本。`fetch_upstream.py` 下载公开固定归档并校验 SHA256，不用 Git，也不会更新本地 SDK。

```bash
uv venv --python 3.11 var/community-review/.venv
uv pip install --python var/community-review/.venv/bin/python \
  'openjiuwen[observability]==0.1.22' pytest pytest-asyncio
var/community-review/.venv/bin/python spikes/community/fetch_upstream.py \
  --out var/community-review/source

SDK_SOURCE=var/community-review/source/agent-core-585bc7bc02f9cae1fe8b3819106ec8ed2b76b106
var/community-review/.venv/bin/python spikes/community/build_candidates.py \
  --upstream "$SDK_SOURCE" --out var/community-review/candidate \
  --patches var/community-review/patches
PYTHONPATH="$SDK_SOURCE" LR_CANDIDATE_ROOT=var/community-review/candidate \
  var/community-review/.venv/bin/python -m pytest -q -o pythonpath= \
  spikes/community/test_candidates.py
var/community-review/.venv/bin/python -m pytest -q spikes/community/test_role_mcp_binding.py
```

OTLP 缺依赖验证必须使用另一个全新环境，不能在上述装了 extra 的环境里仅关遥测配置来模拟“未安装 exporter”：

```bash
uv venv --python 3.11 var/community-review/no-otlp
uv pip install --python var/community-review/no-otlp/bin/python openjiuwen==0.1.22
var/community-review/no-otlp/bin/python spikes/community/reproduce.py team-import
var/community-review/no-otlp/bin/python spikes/community/reproduce.py team-import \
  --codec var/community-review/candidate/openjiuwen/extensions/observability/otlp_codec.py
```

第一个导入预期非零退出；第二个应导入成功并记录实际编码缺依赖的明确提示。Skill 探针退出 0 表示成功记录观察结果，需查看 `result.success`，不能把探针完成误读为 Skill 加载成功。
