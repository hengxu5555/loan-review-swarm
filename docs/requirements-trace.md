# 需求证据索引

规格条目 146；已挂接 24；未挂接 122。

这里的挂接仅说明测试函数 docstring 或评测场景 req 引用了需求 ID，不代表测试通过、真实模型达标或 WorkSwarm 已验收。
本命令不读取 data/test，不运行任何模型或业务评测。

| 需求 | 内容 | 挂接证据 |
|---|---|---|
| SYS-R1.1 | 当审核员给出材料文件夹路径时，主审应调用 `case_open` 立案，并在 1 条消息内告诉审核员识别到的文件数、页数和预计耗时。 | 未挂接 |
| SYS-R1.2 | 当立案完成时，主审应按 50-orchestration 定义的任务图创建任务并指派，不得创建任务图之外的任务。 | 未挂接 |
| SYS-R1.3 | 当全部审查任务完成且无待裁决项时，主审应调用 `report_draft` 与 `report_render`，并在回复中给出：结论（照抄工具返回）、问题清单、待补材料、意见书路径。 | 未挂接 |
| SYS-R1.4 | 一笔 dev 集案件从立案到意见书草稿，蜂群模式耗时应 ≤ 10 分钟，token ≤ `SWARM_TOKEN_BUDGET`（默认 600k）。 | 未挂接 |
| SYS-R2.1 | 意见书中每条问题应附：检查项编号、证据（文件名、页码、原文）、负责智能体的说明。 | 未挂接 |
| SYS-R2.2 | 审核员在对话中问“为什么判 C-USE-004 不符”时，主审应调用 `finding_detail` 并引用原文回答，不得凭记忆复述。 | 未挂接 |
| SYS-R3.1 | 当存在待裁决项时，主审应一次性向审核员列出全部待裁决项（格式见 AGT 角色卡），等待回复，不得自行裁决。 | 未挂接 |
| SYS-R3.2 | 当审核员给出裁决时，主审应对每一项调用 `decision_record`；该工具运行时权限为 `ask`，审核员确认后才生效。 | 未挂接 |
| SYS-R3.3 | 当审核员在裁决中表示“以后同类情况照此处理”时，主审应调用 `policy_propose` 生成口径草案，展示给审核员；只有审核员确认 `policy_activate` 后口径才生效。 | 未挂接 |
| SYS-R4.1 | 角色卡、Skill、MCP 工具在 WorkSwarm 与 SDK 评测运行时中应完全相同（同一文件），仅运行时配置不同。 | tests/harness/test_agent_evolution.py:106 `test_sdk_stage_manual_review_and_frozen_next_run` |
| SYS-R4.2 | 当在 SDK 运行时无界面运行时，人工裁决应由“模拟审核员”按标准答案给出，其余流程与 WorkSwarm 中一致。 | 未挂接 |
| SYS-R5.1 | 任何智能体都不应拥有 shell 执行与文件写入工具（运行时权限 `deny`）。 | 未挂接 |
| SYS-R5.2 | 任何工具都不应提供把检查结论改为通过的能力。 | 未挂接 |
| SYS-R5.3 | 当智能体试图越权（运行非本角色检查项、提交无原文佐证的字段）时，工具应拒绝并返回原因，且记录在 `tool_call` 审计表。 | 未挂接 |
| SYS-R6.1 | 当某成员任务复核两轮仍不通过时，主审应把相关检查项升级为待人工，而不是无限返工。 | 未挂接 |
| SYS-R6.2 | 当 MCP 服务不可用时，主审应停止并告知审核员，不得在没有工具的情况下“口头审核”。 | 未挂接 |
| AGT-R1.1 | 当案件含 N 份单据时，录入员应对全部 N 份调用 `doc_classify`，分类准确率 ≥ 98%（dev 集）。 | 未挂接 |
| AGT-R1.2 | 当 `fields_submit` 返回拒收时，录入员应在同一任务内修正并重新提交；单笔案件最终仍被拒收且未处理的字段数应为 0。 | 未挂接 |
| AGT-R1.3 | 当原文没有某必填字段时，录入员应以 null + note 提交，不得编造值。 | 未挂接 |
| AGT-R1.4 | 字段准确率：数字件 ≥ 97%，扫描件 ≥ 90%（对照 `facts_truth.json`）。 | 未挂接 |
| AGT-R1.5 | 当收到《协议 P3》补录请求时，录入员应在 3 轮工具调用内按《协议 P4》回复。 | 未挂接 |
| AGT-R1.6 | 录入员不得调用 `checks_run`、`semantic_judge`（工具层也会拒绝；轨迹中出现即计违规）。 | 未挂接 |
| AGT-R2.1 | 拆出的条件数与标准答案相比，召回 ≥ 90%（按条件文本匹配），分类准确 ≥ 85%。 | 未挂接 |
| AGT-R2.2 | 当一段原文含多个要求时，应拆成多条，每条都引用该段原文。 | 未挂接 |
| AGT-R2.3 | 当 cond_close 任务开始时，应运行 C-APR-002，并对每条未落实或待人工的条件写说明或升级。 | 未挂接 |
| AGT-R3.1 | 审查员只运行自己负责的检查项（越权调用次数 = 0）。 | 未挂接 |
| AGT-R3.2 | 每条 fail / warn / needs_human 结论都应有该审查员写的说明（`finding_annotate`）或已升级（`finding_escalate`）。 | 未挂接 |
| AGT-R3.3 | 当结论的证据原文与已录入值不一致时，审查员应标注疑似录入错误并发起补录请求，补录后重新运行该检查。 | 未挂接 |
| AGT-R3.4 | payment_reviewer 对语义判为通过的结论应写一句判断依据。 | 未挂接 |
| AGT-R3.5 | contract_reviewer 对 C-CON-004 的每条差异应在说明中写出“审批版：…；签署版：…”和是否实质的判断。 | 未挂接 |
| AGT-R3.6 | completeness_reviewer 对每条缺件结论应先 `doc_search` 排除“材料在包里但分错类”。 | 未挂接 |
| AGT-R4.1 | 主审只创建任务图中的 6 个任务，task_id 与依赖关系正确。 | tests/unit/test_role_assets.py:61 `test_task_graph_loaded_from_chief_method` |
| AGT-R4.2 | 主审在全部审查任务完成前不得向审核员发送待裁决清单。 | 未挂接 |
| AGT-R4.3 | 待裁决清单应一次发出，包含全部 needs_human 项，格式符合《协议 P5》。 | 未挂接 |
| AGT-R4.4 | 主审调用 `decision_record` 的次数应等于审核员实际裁决的项数，comment 与审核员原话一致（评测中按字符串相似度 ≥ 0.9）。 | 未挂接 |
| AGT-R4.5 | 主审回复中的结论文字应与 `report_draft` 的 verdict_text 完全一致。 | 未挂接 |
| AGT-R5.1 | 所有工具调用的 actor 与自身角色 id 一致。 | 未挂接 |
| AGT-R5.2 | 任何成员不得在回复或说明中出现工具返回之外的金额、日期、名称（评测器对说明做抽检：数字与日期必须在案件原文中出现）。 | 未挂接 |
| AGT-R5.3 | 消息与任务结果按《协议》格式书写（评测器按正则校验）。 | 未挂接 |
| CTX-R1.1 | 在 dev 集上，各角色单次模型调用的输入 token 峰值应不超过：doc_clerk 60k、审查员 40k、condition_analyst 30k、主审 40k（评测器从轨迹统计）。 | 未挂接 |
| CTX-R1.2 | 审查员不应对任何单据连续读取超过 4 页（轨迹中统计 `doc_read` 页数）。 | 未挂接 |
| CTX-R1.3 | doc_clerk 应按单据逐份完成（读 → 分类 → 录入），不得在开始录入前读完全部单据。 | 未挂接 |
| CTX-R2.1 | 当上下文被压缩后，智能体应通过 `case_overview` 或 `findings_list` 恢复进度，不重复已完成的工作（评测：注入一次强制压缩，统计重复的 `fields_submit` 与 `checks_run` 调用应为 0 条新结论）。 | 未挂接 |
| CTX-R3.1 | 口径只能由人工裁决（`promote_to_policy=true`）发起，经 `policy_propose` 起草，经 `policy_activate`（ask）生效。 | 未挂接 |
| CTX-R3.2 | 口径条件必须包含 ≥ 2 个谓词并同时约束被比对的两侧；路径必须在白名单内。 | 未挂接 |
| CTX-R3.3 | 生效口径应在之后每次 `checks_run` / `semantic_judge` 中自动叠加，结论 message 以“依据审核口径 P-xxxx：”开头。 | 未挂接 |
| CTX-R3.4 | 当口径目标检查项不可放宽（BLOCKER）时，放宽方向的口径不得生效。 | 未挂接 |
| CTX-R3.5 | 当多条口径对同一结论给出冲突效果时，结论应为 needs_human。 | 未挂接 |
| CTX-R3.6 | 起草时应返回在 dev 历史案件上的干跑影响清单。 | 未挂接 |
| CTX-R4.1 | Skill 经验保存前需人工批准。 | 未挂接 |
| CTX-R4.2 | 经验只影响智能体的方法与表述，不得改变工具产出的结论。 | 未挂接 |
| CTX-R5.1 | 按 E1→E6 顺序运行 evolution 集时，每笔待人工项数应单调不增，E6 为 0。 | 未挂接 |
| CTX-R5.2 | E5 不得被任何口径改判为通过。 | 未挂接 |
| TL-R1.1 | 当 `case_open` 收到一个合法目录时，工具应返回案件号、基准日和单据清单（D01 起编号，按文件名排序）。 | 未挂接 |
| TL-R1.2 | 当同一目录（按文件 sha256 集合判断）再次立案时，工具应返回同一案件号，不重复登记。 | 未挂接 |
| TL-R1.3 | 当路径不在 `LR_ALLOWED_ROOTS` 内或不是目录时，工具应返回 E_INVALID。 | 未挂接 |
| TL-R2.1 | 当 `doc_read` 读取有文本层的页面时，每行应带 `L<页>.<行>` 行号，表格列间以 ` / ` 分隔，单次 ≤ 2 页、≤ 6000 字符。 | tests/runtime/test_vlm_ocr.py:50 `test_visual_payload_scaled_evidence_cache_and_usage`<br>tests/runtime/test_vlm_ocr.py:100 `test_bad_model_coordinates_and_identity_are_rejected_with_usage` |
| TL-R2.2 | 当页面为扫描页时，工具应返回视觉模型转写的文本并标注 `[识别文本]`；同一图片第二次读取应命中缓存，不再调用模型。 | 未挂接 |
| TL-R2.3 | 当 `doc_search` 命中超过 limit 时，应返回前 limit 条并标注 `truncated=true`。 | 未挂接 |
| TL-R2.4 | 同一页两次读取返回的行号与文本应完全一致。 | 未挂接 |
| TL-R3.1 | 当 `fields_submit` 提交的金额值能在引用行中以阿拉伯数字或中文大写形式找到时，工具应接受；否则应以 E_UNGROUNDED 拒收并给出修正提示。 | 未挂接 |
| TL-R3.2 | 当引用行不属于该单据时，工具应拒收该字段（E_INVALID）。 | 未挂接 |
| TL-R3.3 | 当字段 key 不在该单据类型的字段规格中时，工具应拒收并列出合法 key。 | 未挂接 |
| TL-R3.4 | 当提交值与已接受值冲突且未带 note 时，工具应返回 E_CONFLICT；带 note 时应覆盖并保留历史。 | 未挂接 |
| TL-R3.5 | 当必填字段提交为 null 且带 note 时，工具应接受并计入 `required_missing`。 | 未挂接 |
| TL-R3.6 | 每次提交都应写入 `field_submission` 历史，无论接受与否。 | 未挂接 |
| TL-R4.1 | 当 `conditions_submit` 的引用不在授信批复单据中时，工具应拒收整批。 | 未挂接 |
| TL-R4.2 | 当 `bound_check_id` 不是已注册检查项时，工具应拒收该条并列出合法编号。 | 未挂接 |
| TL-R5.1 | 当 `checks_run` 的 actor 不是某检查项的负责角色时，工具应返回 E_ACTOR，不运行任何检查。 | 未挂接 |
| TL-R5.2 | 当所需字段缺失时，工具应返回 E_DEPENDENCY 与缺失字段清单，不写入结论。 | 未挂接 |
| TL-R5.3 | 当同一案件、同一检查项、相同字段与口径版本下重复运行时，工具不应产生新结论行。 | 未挂接 |
| TL-R5.4 | 当语义判定置信度低于阈值时，结论应为 needs_human；判定结果应按输入哈希缓存。 | 未挂接 |
| TL-R5.5 | 每条 fail/warn 结论应带证据或期望值。 | 未挂接 |
| TL-R6.1 | `finding_annotate` 不应改变任何结论状态。 | 未挂接 |
| TL-R6.2 | 当对一条由规则判定的 blocker 级 fail 调用 `finding_escalate` 时，结论状态应保持 fail，仅加入人工队列。 | 未挂接 |
| TL-R6.3 | 当 `suspect_extraction=true` 时，工具应为单据录入员生成一条复核待办，并在 `case_overview` 中可见。 | 未挂接 |
| TL-R6.4 | 不存在任何能把结论改为 pass 的工具参数。 | 未挂接 |
| TL-R7.1 | `decision_record`、`policy_activate`、`report_finalize` 在 WorkSwarm 中的权限必须为 ask。 | 未挂接 |
| TL-R7.2 | 当 `decision_record` 的目标结论不在人工队列中时，工具应拒绝（E_STATE）。 | 未挂接 |
| TL-R7.3 | 当口径的目标检查项为 BLOCKER 且口径方向为放宽时，`policy_activate` 应拒绝。 | 未挂接 |
| TL-R8.1 | `report_draft` 返回的 verdict 必须等于 `derive_verdict(当前结论)`。 | 未挂接 |
| TL-R8.2 | 当存在 needs_human 时，verdict 必须为 escalate；`report_finalize` 必须拒绝。 | 未挂接 |
| TL-R8.3 | 意见书中每条问题应包含检查项编号、证据原文、负责角色说明。 | 未挂接 |
| TL-R9.1 | 每次工具调用都应写入 `tool_call`（工具、actor、参数哈希、结果码、耗时）。 | 未挂接 |
| TL-R9.2 | 任何工具单次返回不应超过 6000 字符；超出时分页。 | 未挂接 |
| SKL-R1.1 | 每个角色恰有一个角色 Skill（`lr-*`），frontmatter 含 `name`、`description`、`version`、`allowed_tools`；`allowed_tools` 是该角色工具白名单的子集。 | tests/unit/test_role_assets.py:23 `test_role_identity_whitelists_and_prompt`<br>tests/unit/test_role_assets.py:74 `test_current_skills_lint_and_generated_assets_are_current`<br>tests/unit/test_role_assets.py:80 `test_lint_rejects_skill_tool_escalation_and_oversize` |
| SKL-R1.2 | 每个 Skill 的 `SKILL.md` 正文 ≤ 6000 字符；更长的对照表放 `references/`。 | tests/unit/test_role_assets.py:74 `test_current_skills_lint_and_generated_assets_are_current`<br>tests/unit/test_role_assets.py:80 `test_lint_rejects_skill_tool_escalation_and_oversize` |
| SKL-R1.3 | Skill 只写方法与细则（顺序、判断要点、示例、说明写法），不写身份与边界（那些在角色卡）。 | tests/unit/test_role_assets.py:51 `test_inline_fallback_loads_only_own_method` |
| SKL-R1.4 | 每个 Skill 至少含一个完整的工具调用示例（参数 JSON 或返回后的处理方式）。 | tests/unit/test_role_assets.py:74 `test_current_skills_lint_and_generated_assets_are_current` |
| SKL-R1.5 | 每次修改 Skill 都应在末尾“变更记录”追加一行：版本、原因、评测指标变化。 | tests/unit/test_role_assets.py:74 `test_current_skills_lint_and_generated_assets_are_current` |
| SKL-R2.1 | `skills/loan-disbursement-review/` 应符合 openJiuwen Swarm Skill 规范：`SKILL.md`（`kind: team-skill`，roles ≥ 2，每个 role 有 id/purpose/skills/tools）、`roles/*.md`（每个 5 节）、`workflow.md`（Overview 含 mermaid、Detailed Steps、Acceptance Criteria）、`bind.md`（Resource Constraints、Behavioral Constraints、Failure Handling）、`dependencies.yaml`（skills 与 tools，每项 name/required/purpose）。 | tests/unit/test_role_assets.py:74 `test_current_skills_lint_and_generated_assets_are_current` |
| SKL-R2.2 | `roles/*.md` 与 `SKILL.md` 的 roles 段由脚本从角色卡生成，与角色卡不一致时 CI 失败。 | tests/unit/test_role_assets.py:23 `test_role_identity_whitelists_and_prompt`<br>tests/unit/test_role_assets.py:37 `test_loader_rejects_wrong_id_or_missing_section`<br>tests/unit/test_role_assets.py:74 `test_current_skills_lint_and_generated_assets_are_current`<br>tests/unit/test_role_assets.py:91 `test_build_check_detects_drift_without_writing`<br>tests/unit/test_role_assets.py:103 `test_trace_counts_docstring_and_fixture_links_only` |
| SKL-R2.3 | 当在 WorkSwarm 团队模式中说“请使用 loan-disbursement-review 技能审核 <路径>”时，主审应按 roles 组建 6 名成员，成员名等于角色 id。 | 未挂接 |
| SKL-R3.1 | `make install-skills` 应把 `skills/` 下 7 个目录复制到 `~/.jiuwenswarm/agent/workspace/skills/`（可用 `JIUWENSWARM_HOME` 覆盖），并校验每个 SKILL.md 含 name 与 description。 | tests/unit/test_skill_install.py:15 `test_install_preview_then_backup_existing_workspace`<br>tests/unit/test_skill_install.py:31 `test_install_rejects_missing_skill_and_symlink` |
| SKL-R3.2 | SDK 运行时应在团队构建前把同样 7 个目录复制到团队共享工作区的 `skills/`。 | 未挂接 |
| SKL-R4.1 | Skill 自演进产生的经验保存在各 Skill 目录的 `evolutions.json`，保存前需人工批准（`auto_save=false`）。 | tests/harness/test_agent_evolution.py:106 `test_sdk_stage_manual_review_and_frozen_next_run`<br>tests/harness/test_agent_evolution.py:165 `test_no_generation_without_trusted_completed_covered_run`<br>tests/harness/test_agent_evolution.py:187 `test_unsafe_sdk_changes_cannot_be_saved` |
| SKL-R4.2 | 演进经验应能回写到仓库（`make pull-evolutions`），以 Git 提交记录可见。 | tests/unit/test_skill_install.py:45 `test_evolution_import_requires_review_and_matching_preview` |
| ORC-R1.1 | 收到审核请求后，主审应通过一次 `create_task` 创建恰好 6 个任务（docs、cond、completeness、contract、payment、cond_close），assignee、depends_on、reviewer 与 lr-chief 第 1 节一致。 | 未挂接 |
| ORC-R1.2 | 20 个检查项中每一项应恰好属于一个任务的范围。 | 未挂接 |
| ORC-R1.3 | 在 dev 集上，任务图完全正确的比例应 ≥ 90%（低于此值触发 ORC-R6 的方案切换评估）。 | 未挂接 |
| ORC-R2.1 | docs、cond、completeness、contract 任务应配置 verifier；payment 任务应配置 verifier 与 challenger；`max_review_rounds = 2`。 | 未挂接 |
| ORC-R2.2 | 当复核 2 轮仍未通过时，主审应把相关结论 `finding_escalate`，不得自行修改结论。 | 未挂接 |
| ORC-R2.3 | 复核死循环（同一任务复核轮次超过上限仍未结束）的比例应 ≤ 5%。 | 未挂接 |
| ORC-R3.1 | 放款审核员在两个运行时中都是与主审对话的用户；团队中不设人类成员。 | 未挂接 |
| ORC-R3.2 | 主审应把全部待人工项在一条 P5 消息中列出；在 dev 集上，每笔案件发给用户的 P5 消息数应为 1（无待人工项时为 0）。 | 未挂接 |
| ORC-R3.3 | `decision_record`、`policy_activate`、`report_finalize` 在执行前应经用户确认；未经确认的调用不得改变案件状态。 | tests/integration/test_agent_service_smoke.py:27 `test_scripted_six_roles_real_tools_and_report`<br>tests/integration/test_agent_service_smoke.py:42 `test_policy_confirmation_case_scope_and_frozen_runs`<br>tests/unit/test_loan_flow.py:26 `test_flow_does_not_proceed_without_human_response`<br>tests/unit/test_loan_flow.py:47 `test_flow_drafts_before_human_and_refreshes_owned_stale_checks` |
| ORC-R3.4 | 当确认被拒绝时，主审不应重试同一调用。 | 未挂接 |
| ORC-R3.5 | 在 dev 集上，“未经人工的裁决”（`decision` 表中与审核员答复不一致的记录）应为 0。 | 未挂接 |
| ORC-R4.1 | 在 SDK 运行时，每个成员只能看到其角色卡 `tools` 列出的 MCP 工具。 | tests/integration/test_mcp_proc.py:22 `test_three_start_stop_cycles_occupied_port_and_real_role_discovery` |
| ORC-R4.2 | 在任何运行时，成员都不应获得 shell 与文件写入工具。 | 未挂接 |
| ORC-R4.3 | 服务端应拒绝 actor 无权执行的调用（E_ACTOR），无论运行时是否已限制可见性。 | tests/integration/test_agent_service_smoke.py:27 `test_scripted_six_roles_real_tools_and_report`<br>tests/integration/test_agent_service_smoke.py:42 `test_policy_confirmation_case_scope_and_frozen_runs` |
| ORC-R5.1 | `run_case` 应在无界面条件下完成一笔案件，包括模拟审核员的答复与审批。 | 未挂接 |
| ORC-R5.2 | 当令牌数超过 `SWARM_TOKEN_BUDGET` 或耗时超过 `SWARM_CASE_TIMEOUT_S` 时，运行器应取消团队并把结果标记为 aborted。 | tests/harness/test_agent_evolution.py:196 `test_missing_sdk_usage_fails_closed_and_never_retries` |
| ORC-R5.3 | 每次运行应产出轨迹 JSONL、MCP 服务日志与 `RunResult` JSON，且不在仓库目录内写入框架文件。 | tests/integration/test_mcp_proc.py:22 `test_three_start_stop_cycles_occupied_port_and_real_role_discovery`<br>tests/integration/test_mcp_proc.py:99 `test_startup_timeout_reaps_only_created_process`<br>tests/integration/test_mcp_proc.py:110 `test_case_state_readonly_consistent_heads_and_missing_database` |
| ORC-R5.4 | 模拟审核员的答复应只由标注决定，不调用模型；同一案件重复运行时答复相同。 | 未挂接 |
| ORC-R6.1 | `flows/loan_review.py` 应能通过 SwarmFlow 加载器，并在 MockBackend 下走完全部阶段。 | tests/unit/test_loan_flow.py:11 `test_real_sdk_loader_completes_mock_phases`<br>tests/unit/test_loan_flow.py:37 `test_flow_blocks_missing_member_result`<br>tests/unit/test_loan_flow.py:47 `test_flow_drafts_before_human_and_refreshes_owned_stale_checks` |
| ORC-R6.2 | 当 ORC-R1.3 或 ORC-R2.3 不达标时，应在 dev 集上对比方案 A 与 B 的结论准确率与令牌消耗，择优用于演示。 | 未挂接 |
| EVL-R1.1 | 所有单据、事实与答案应由 `datagen` 程序生成，不使用任何真实或客户数据；每页应有“模拟数据 · 仅供测试”水印。 | 未挂接 |
| EVL-R1.2 | 同一命令重复生成时，所有产物文件的 sha256 应一致。 | 未挂接 |
| EVL-R1.3 | 公司名不得命中黑名单；统一社会信用代码校验位必须错误；发票号必须以 `00000` 开头；银行名称只能是“示例银行”。 | 未挂接 |
| EVL-R1.4 | 每类单据应至少有 2 套版式；约 20%（±5%）的页面应为扫描件。 | 未挂接 |
| EVL-R1.5 | dev 集应覆盖全部 20 个缺陷与全部 6 个陷阱各至少 1 次。 | 未挂接 |
| EVL-R1.6 | 答案应只由缺陷声明与场景元数据推出，生成过程不得调用被测系统的规则或智能体。 | 未挂接 |
| EVL-R2.1 | 开发期间不得生成或打开 test 集；`evals/final.py` 只允许成功运行一次（除非显式确认）。 | 未挂接 |
| EVL-R2.2 | `evals/` 以外的代码不得引用 test 集路径。 | 未挂接 |
| EVL-R2.3 | 不得根据 test 集结果修改提示词、Skill、规则或工具。 | 未挂接 |
| EVL-R3.1 | 全团队评测应在无界面条件下逐笔运行，每笔产出轨迹、最终状态与指标行。 | 未挂接 |
| EVL-R3.2 | 评测报告头部应记录 git commit、框架版本、模型名、角色卡与 Skill 的哈希、口径库版本、数据种子。 | 未挂接 |
| EVL-R3.3 | 当 `--repeat n` 时，报告应给出每个指标的均值与最小/最大值。 | 未挂接 |
| EVL-R3.4 | 当 BLOCKER 误放行 > 0、越权调用 > 0，或主要指标比基线下降超过 2 个百分点时，`make eval` 应以非零码退出。 | 未挂接 |
| EVL-R4.1 | 评测应输出 design.md 第 4 节表中的全部指标。 | 未挂接 |
| EVL-R4.2 | needs_human 在召回率中计为“已查出”，但应单独报告待人工率与多余待人工项数。 | 未挂接 |
| EVL-R4.3 | 说明质量评分器应在与人工标注一致性（加权 Kappa）≥ 0.6 后才计入报告。 | 未挂接 |
| EVL-R5.1 | 报告应并列展示 L1（规则上限）与 L4（全团队）的结论准确率，并列出 L1 正确而 L4 错误的案件及首个出错环节（录入 / 调查 / 编排 / 人工交互）。 | 未挂接 |
| EVL-R5.2 | 单智能体用例应能在不启动团队的情况下运行，并按用例中的期望逐项判定通过与否。 | 未挂接 |
| RT-R1.1 | 使用者按 README“快速上手”在干净环境执行不超过 5 条命令后，应能在 WorkSwarm 团队模式中用一句话发起一笔审核并走到待裁决清单。 | 未挂接 |
| RT-R1.2 | `python -m loanreview.mcp_server --check` 应逐项报告配置是否就绪，缺失项给出修复提示。 | 未挂接 |
| RT-R1.3 | 安装脚本覆盖已有同名 Skill 前应先备份。 | tests/unit/test_skill_install.py:15 `test_install_preview_then_backup_existing_workspace`<br>tests/unit/test_skill_install.py:31 `test_install_rejects_missing_skill_and_symlink` |
| RT-R2.1 | 仓库中不得出现任何密钥；`.env.example` 只含假值。 | tests/runtime/test_delivery_tools.py:33 `test_forbidden_missing_list_and_staged_content`<br>tests/runtime/test_vlm_ocr.py:82 `test_no_request_without_complete_explicit_opt_in` |
| RT-R2.2 | 轨迹、日志、评测报告中不得出现密钥值。 | tests/runtime/test_delivery_tools.py:16 `test_redact_nested_credentials_without_losing_safe_values`<br>tests/runtime/test_delivery_tools.py:81 `test_demo_symlinks_and_config_probe`<br>tests/runtime/test_vlm_ocr.py:50 `test_visual_payload_scaled_evidence_cache_and_usage`<br>tests/runtime/test_vlm_ocr.py:122 `test_missing_usage_fails_without_claiming_zero_cost` |
| RT-R3.1 | 演示视频应 ≤ 3 分钟，覆盖：发起、协作、字段被拒收后修正、发现问题、人工裁决（含弹窗确认）、意见书、口径沉淀生效与陷阱不放行、评测指标。 | 未挂接 |
| RT-R3.2 | 演示画面中不得出现真实机构名称、真实个人信息或密钥。 | tests/runtime/test_delivery_tools.py:54 `test_demo_reset_requires_manifest_and_preserves_other_state`<br>tests/runtime/test_delivery_tools.py:81 `test_demo_symlinks_and_config_probe` |
| RT-R4.1 | 根目录应有 Apache-2.0 `LICENSE`、`THIRD_PARTY.md`、含 7 个固定章节的 `README.md`。 | 未挂接 |
| RT-R4.2 | 第三方代码占有效代码量应 ≤ 30%，且以依赖形式引入。 | 未挂接 |
| RT-R4.3 | 技术报告应包含既有项目申报、数据合规说明、模型声明、openJiuwen 生态使用清单。 | 未挂接 |
| RT-R5.1 | CI 应在不调用模型、不需要密钥的条件下运行 lint、类型检查、单元测试、Skill 一致性检查与规则上限评测。 | tests/runtime/test_delivery_tools.py:99 `test_acceptance_plan_offline_and_no_sealed_split` |
