# 批复条件类别判别

判别顺序：先看是否要求“提供某份材料”（documents），再看是否涉及担保（guarantee），再看是否限定用途（purpose）或金额（amount），
剩下的“放款前必须完成某事项”归 pre_disbursement，其余归 other。

| 原文特征 | category |
|---|---|
| “提供/出具/提交 …决议/证明/文件/合同” | documents |
| “追加/由 … 提供保证/抵押/质押”、“办妥抵押登记” | guarantee |
| “仅用于/不得用于/专项用于” | purpose |
| “不超过 … 万元/比例不超过 …” | amount |
| “放款前须 …/落实 … 后方可放款”（非以上类型） | pre_disbursement |
| 贷后要求（“按季报送”“定期检查”） | other |

易错：
- “办妥抵押登记后放款”属于 guarantee（担保落实），不是 pre_disbursement。
- “采用受托支付”属于 pre_disbursement（支付方式要求），对应 C-USE-007。


本文名称和数值均为 synthetic 示例，分类线索不能替代服务端检查或人工裁决。
