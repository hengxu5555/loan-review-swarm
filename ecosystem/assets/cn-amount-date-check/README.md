# 中文金额日期纯函数 Skill

输入输出和约定见 SKILL.md。依赖 Python 3.11+ 标准库，无 SDK/项目包/网络依赖。复制整个 cn-amount-date-check 目录即可运行，既可给 Agent 读 SKILL.md，也可直接导入 scripts.amount_date。

```bash
python scripts/amount_date.py --self-test
python -m unittest discover -s tests
```

金额计算使用 Decimal，拒绝 NaN、负数、尾部垃圾、重复单位、金额精度超过两位；不会将 1.001 静默四舍五入。日历计算使用 date，明确月末截断约定。校验结果是计算事实，不是放款规则判定或鉴真结论。对于全部中文数字的无单位长串、重复亿万、模糊扫描字形，保守拒绝。Skill 原生挂载和模型行为尚未评测。
