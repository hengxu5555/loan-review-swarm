# [Bug]: 基础安装导入 agent_teams 时依赖 observability extra 中的 OTLP exporter

状态：**未发布的 issue 与补丁说明草稿**。

## 环境、现象与固定版本

Python 3.11.15 / macOS；全新虚拟环境，仅安装 PyPI **`openjiuwen==0.1.22`**，未安装 exporter、未配置模型、未执行外部模型请求。执行 `from openjiuwen.agent_teams import TeamAgentSpec` 即失败：

```text
ModuleNotFoundError: No module named 'opentelemetry.exporter'
```

2026-12-07 同时核对并运行固定 develop `585bc7bc02f9cae1fe8b3819106ec8ed2b76b106`，在同一无 exporter 依赖环境中重复该结果。该日期 GitHub 与 AtomGit develop revision 相同。

固定证据：[optional observability 依赖](https://github.com/openJiuwen-ai/agent-core/blob/585bc7bc02f9cae1fe8b3819106ec8ed2b76b106/pyproject.toml#L132)、[codec 的顶层导入](https://github.com/openJiuwen-ai/agent-core/blob/585bc7bc02f9cae1fe8b3819106ec8ed2b76b106/openjiuwen/extensions/observability/otlp_codec.py#L14)。

## 复现

```bash
uv venv --python 3.11 /tmp/jiuwen-otlp-repro
uv pip install --python /tmp/jiuwen-otlp-repro/bin/python openjiuwen==0.1.22
/tmp/jiuwen-otlp-repro/bin/python reproduce.py team-import
```

附件 `spikes/community/reproduce.py` 会记录三种 exporter distribution 均不存在，并阻止 socket 网络。简化导入链：

```text
agent_teams → harness.rails.evolution
→ agent_evolving.trajectory.processor
→ extensions.observability.otlp_codec
→ opentelemetry.exporter.otlp.proto.common._internal.trace_encoder
```

预期：未启用 OTLP 编码/导出时，基础团队模块导入不要求 exporter；真正编码 OTLP 时缺少依赖应明确提示安装 extra。若维护者希望 exporter 成为必需依赖，则也可选择调整依赖与说明，但需要明确这一契约。

## 最小候选与验证

`patches/0002-lazy-otlp-codec-import.patch` 将 `encode_spans` 的导入推迟到两处实际编码入口。没有修改 OTLP 数据格式、trace 字段、provider 生命周期或异常吞噬策略。仅当缺的是 `opentelemetry.exporter` 模块时增加 `openjiuwen[observability]` 安装提示；其他缺失模块保留原异常。

无 exporter 的真实干净环境，应用单模块候选（通过显式 import hook，不修改 site-packages）后：

```json
{"result":{"imported":"TeamAgentSpec"},"encoding_without_exporter":"OTLP encoding requires openjiuwen[observability]; install that extra before exporting spans","status":"observed"}
```

上述前后对照分别在 0.1.22 wheel 和固定 develop 全源码归档上执行。另在 exporter 已安装时比较两条编码入口的实际 JSON 与 addressed sequences，结果保持一致。测试没有模型请求，也没有发送遥测。未执行上游完整 observability 测试集，候选尚待维护者审阅。

当前下游可使用 `pip install 'openjiuwen[observability]==0.1.22'` 或显式 exporter 依赖避开导入失败；这是 workaround，不代表基础安装已修复。

## 重复检索与待发布项

2026-12-07 初步检索 `opentelemetry.exporter` / `otlp_codec`，发现 [#1852](https://github.com/openJiuwen-ai/agent-core/issues/1852) 涉及在线训练误告警，现象不同。检索不是“没有重复问题”的证明；发布前应重新检查 AtomGit 最新 issue/PR。当前没有 issue 编号、没有提交、没有 PR 或维护者结论。
