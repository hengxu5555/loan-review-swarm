# 授信批复条件核对 · 0.1.1

这个独立 Skill 用于整理带行号的授信批复，供人工逐条核对放款前提。脚本只需要 Python 3.11 标准库。无需账号、模型、联网或原业务工程。

## 运行与复核

在本目录运行以下命令。第一条运行单元测试，第二条打印一条合成的跨页条件。

```sh
python3 -B -I -S -m unittest discover -s tests -v
python3 -B -I -S scripts/conditions.py --self-test
```

如需处理自己的脱敏行，以下示例可在本目录的 Python 解释器中执行。

```python
from scripts.conditions import candidates, validate_coverage

lines = [
    {"ref": "D01:L1.1", "text": "放款前提条件：放款前提供股东会决议"},
    {"ref": "D01:L1.2", "text": "示例银行/所有主体和号码均为虚构"},
    {"ref": "D01:L1.3", "text": "1/1"},
]
items = candidates(lines)
assert items == [{
    "text": "放款前提供股东会决议",
    "refs": ["D01:L1.1"],
    "confidence": 1,
    "requires_review": True,
}]
assert validate_coverage(items, lines) == {
    "covered": True,
    "scope": "detected_candidates_only",
    "requires_full_review": True,
}
```

每份文档须从第 1 页起按顺序传入所有原文行。每行的 `ref` 是唯一的文档、页与行标识，`text` 是原文，`confidence` 可选。合并续行时取最低置信度。缺省值 1 只是脚本约定，不能解读为识别准确率。一次最多 5,000 行，每行最多 20,000 字符。重复或非法引用会触发 `ValueError`。

## 0.1.1 修复了什么

此前 0.1.0 独立版会把分开的页码拼进条件，还可能略过带有样本字样的完整业务要求。本次仅更新独立版，未修改旧包或工作台。

- 仅当合成页脚完整匹配、其下一行是同页末行、行号连续，且页码与所见完整页序吻合时，才跳过拆开的页码。没有页脚佐证的比例、页序缺口或页数不符的数字仍按正文处理。
- 遇到“示例银行/所有主体和号码均为虚构，仍须核对合同。”及“第 1 页附表须随批复一并核验。”这类内容时，脚本保留整行供核对。
- 总页数根据输入所含的页码推断，无法识别缺失的尾页。请先向原始材料核实页数。候选和行号核验仅覆盖脚本已识别的段落。人工应通读批复，检查证据和例外条件，不能据此直接作出放款决定。

`validation.json` 保存脱敏的本地合成测试记录和复验命令。未使用真实客户资料或模型。未评测召回率。工作台接口另需获授权的宿主及 loan-review-mcp 连接器。操作顺序见 [SKILL.md](SKILL.md)，`references/` 中两份历史资料仅供追溯，其中旧接口和旧拆分示例不用于本版执行。

许可见 [LICENSE](LICENSE)。
