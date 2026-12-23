# 30 工具 · 需求

## TL-R1 立案
1. 当 `case_open` 收到一个合法目录时，工具应返回案件号、基准日和单据清单（D01 起编号，按文件名排序）。
2. 当同一目录（按文件 sha256 集合判断）再次立案时，工具应返回同一案件号，不重复登记。
3. 当路径不在 `LR_ALLOWED_ROOTS` 内或不是目录时，工具应返回 E_INVALID。

## TL-R2 读单据
1. 当 `doc_read` 读取有文本层的页面时，每行应带 `L<页>.<行>` 行号，表格列间以 ` | ` 分隔，单次 ≤ 2 页、≤ 6000 字符。
2. 当页面为扫描页时，工具应返回视觉模型转写的文本并标注 `[识别文本]`；同一图片第二次读取应命中缓存，不再调用模型。
3. 当 `doc_search` 命中超过 limit 时，应返回前 limit 条并标注 `truncated=true`。
4. 同一页两次读取返回的行号与文本应完全一致。

## TL-R3 字段录入与原文佐证
1. 当 `fields_submit` 提交的金额值能在引用行中以阿拉伯数字或中文大写形式找到时，工具应接受；否则应以 E_UNGROUNDED 拒收并给出修正提示。
2. 当引用行不属于该单据时，工具应拒收该字段（E_INVALID）。
3. 当字段 key 不在该单据类型的字段规格中时，工具应拒收并列出合法 key。
4. 当提交值与已接受值冲突且未带 note 时，工具应返回 E_CONFLICT；带 note 时应覆盖并保留历史。
5. 当必填字段提交为 null 且带 note 时，工具应接受并计入 `required_missing`。
6. 每次提交都应写入 `field_submission` 历史，无论接受与否。

## TL-R4 批复条件
1. 当 `conditions_submit` 的引用不在授信批复单据中时，工具应拒收整批。
2. 当 `bound_check_id` 不是已注册检查项时，工具应拒收该条并列出合法编号。

## TL-R5 检查
1. 当 `checks_run` 的 actor 不是某检查项的负责角色时，工具应返回 E_ACTOR，不运行任何检查。
2. 当所需字段缺失时，工具应返回 E_DEPENDENCY 与缺失字段清单，不写入结论。
3. 当同一案件、同一检查项、相同字段与口径版本下重复运行时，工具不应产生新结论行。
4. 当语义判定置信度低于阈值时，结论应为 needs_human；判定结果应按输入哈希缓存。
5. 每条 fail/warn 结论应带证据或期望值。

## TL-R6 结论与升级
1. `finding_annotate` 不应改变任何结论状态。
2. 当对一条由规则判定的 blocker 级 fail 调用 `finding_escalate` 时，结论状态应保持 fail，仅加入人工队列。
3. 当 `suspect_extraction=true` 时，工具应为单据录入员生成一条复核待办，并在 `case_overview` 中可见。
4. 不存在任何能把结论改为 pass 的工具参数。

## TL-R7 人工裁决与口径
1. `decision_record`、`policy_activate`、`report_finalize` 在 WorkSwarm 中的权限必须为 ask。
2. 当 `decision_record` 的目标结论不在人工队列中时，工具应拒绝（E_STATE）。
3. 当口径的目标检查项为 BLOCKER 且口径方向为放宽时，`policy_activate` 应拒绝。

## TL-R8 意见书
1. `report_draft` 返回的 verdict 必须等于 `derive_verdict(当前结论)`。
2. 当存在 needs_human 时，verdict 必须为 escalate；`report_finalize` 必须拒绝。
3. 意见书中每条问题应包含检查项编号、证据原文、负责角色说明。

## TL-R9 审计与体积
1. 每次工具调用都应写入 `tool_call`（工具、actor、参数哈希、结果码、耗时）。
2. 任何工具单次返回不应超过 6000 字符；超出时分页。
