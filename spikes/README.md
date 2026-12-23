# ORC-T1 离线 SDK 探针（0.1.19.post2）

这些记录只描述已执行的本地验证。没有调用外部模型，也没有把 mock 运行计为模型端到端成功。

| 探针 | 当前结论 | 可复现证据 |
|---|---|---|
| S1–S5 WorkSwarm 导入、界面、调度、原生审批 | 待真实 WorkSwarm 环境验证。通用 stdio 没有可验证审批侧通道，因此三个 ASK 工具默认拒绝。 | `mcp_server/__main__.py`、`agent_server.py` |
| S6 SDK 流式 idle / completed | 真实 `TeamAgent.stream` + 显式协调替身：idle 不关闭，completed 哨兵关闭，并执行 finally。 | `.venv/bin/python spikes/sdk_stream_probe.py`；`tests/harness/test_stream_probe.py` |
| S7 Skill 文件读取 | **原生路径未通过**：关闭系统操作后，SDK SkillTool 依赖的 `sys_operation.fs()` 不存在。保留失败断言，采用规格允许的同角色 Skill 正文内联；显式空 Skill rail 阻止 SDK 自动发现共享技能。 | `tests/harness/test_team_spec.py` |
| S8 SDK flow 后端 | 包装与 mock 流程由独立 flow 测试验证；真实模型/后端联调待测。 | `flows/loan_review.py` 及对应测试 |
| S9 中断工具上下文与确认 | 真实 `ToolCallInterruptRequest` 保留 tool name / id / args。真实确认 rail 仅接受本次明确回复；一次性 nonce 由可信主机签发，绑定 run / role / 原始参数 / 资源版本。 | `tests/harness/test_confirmation.py`、`test_agent_http.py`、`tests/integration/test_agent_foundation.py` |

## 已采用的 SDK 适配

- 六个角色各自连接 `/r/<role>/mcp`；独立 bearer 只留内存。SDK 序列化规范不含模型 key / bearer。
- 主审的自定义确认 rail 基于真实 `ConfirmInterruptRail`，禁用自动同意和记住同意；恢复使用 `InteractiveInput.update(interaction_id, response)`。
- MCP 每次调用都重新解析能力凭据，撤销后现有连接也不能继续调用。主路径 `/mcp` 可列出 25 工具，但调用仍受实际角色与案件权限检查。
- 对 policy_activate 确认冻结完整 policy version / payload；decision_record 冻结 current finding / facts；report_finalize 冻结 report / facts / current findings / document fields。首次中断到签发前、签发后到消费时均检查变化。三个 ASK 同时绑定新流程 `FieldValueRow.payload`、单据分类 `DocumentRow.payload` 和旧字段快照，字段更正无需等到派生 facts 同步就会使授权失效。
- `harness/run_case.py` 只运行真实 SDK。配置缺失时不创建案件、不请求模型；无 pipeline 回退。默认预算 600000 tokens / 900 秒，退出 finally 关闭团队与连接、撤销凭据。
- 轨迹只保存真实事件的允许元数据；不保存模型思考、完整工具参数、原文或密钥。实际业务审计与原文证据由服务端记录。

## 本地验证命令

```bash
.venv/bin/pytest -q tests/harness tests/integration/test_agent_foundation.py
PYTHONPATH=src .venv/bin/python -m loanreview.harness.run_case --check
# 配置完成后由使用者显式运行，下面命令在本次开发中未执行：
PYTHONPATH=src .venv/bin/python -m loanreview.mcp_server --transport http
PYTHONPATH=src .venv/bin/python -m loanreview.harness.run_case --case-dir data/dev/dev-001
```

完整 ORC-T1 仍包含真实 WorkSwarm 和真实模型待测项，不能因这些离线检查通过而勾选整个任务完成。
