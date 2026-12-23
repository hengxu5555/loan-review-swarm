# 带证据的字段抽取方法 Skill

输入：可信服务端的字段规格与稳定行号原文，Agent 的候选提交。输出：被证据受理的值/引用，或明确拒收原因；没有证据则保留未知。此 Skill 不自行做 OCR，也不生成原文。

依赖：Python 3.11+ 标准库即可运行独立文本示例；使用 lr 全量金额/日期/明细校验时需 loan-review-mcp 和完整项目依赖。复制目录后运行：

```bash
python scripts/grounding.py --self-test
python -m unittest discover -s tests
```

接任意带行号阅读器：host 将 specs 与 lines 单独传入 check，不让模型覆写它们；refs 必须存在，文本值必须在引用内完整出现，跨单据拼接拒收。check 不接收文件名或答案；null 要说明缺失原因。通用 adapter 对非文本类型返回 E_UNSUPPORTED，不能称为完整金融字段解析。

lr 实际步骤为 doc_read → field_spec → fields_submit → fields_get；原文行号格式 D01:L1.3，拒收时再次 doc_read 并纠正。当前本地回归证明协议行为，不代表真实模型抽取率、OCR成绩或鉴真能力。
