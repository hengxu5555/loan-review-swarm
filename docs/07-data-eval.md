# 07 合成数据与评测

比赛不提供数据，演示必须用脱敏的模拟数据；FAQ 同时禁止伪造指标、禁止在测试集上调参。
因此数据与评测按“先定答案、再造单据、只在 dev 上迭代、test 只跑一次”组织。

## 7.1 数据集划分

| split | 笔数 | 用途 | 规则 |
|---|---|---|---|
| `dev` | 20 | 日常开发、调提示词、调规则 | 可以看答案、反复跑 |
| `test` | 10 | 最终评测，写进技术报告和视频 | **开发期间不许打开**；只在 T24 跑一次；场景组合与 dev 不同 |
| `evolution` | 6 | 口径演进演示与评测（见 06 章 6.3） | 按顺序运行 |

每笔业务目录：

```
data/<split>/<case_id>/
├── docs/                 # 单据 PDF（含扫描页）
├── manifest.json         # 每个文件的真实 doc_type、版本标签、是否扫描 —— 用于评测分类与抽取
├── facts_truth.json      # 生成时使用的真实事实（CaseFacts 同构，无证据）—— 用于评测抽取
└── ground_truth.json     # GroundTruth：应查出的问题与期望结论
```

## 7.2 生成流程（`datagen/`）

```
scenario YAML ──► 1 生成真实事实（facts_truth） ──► 2 注入缺陷（改事实或改单据） ──► 3 渲染单据 ──► 4 写答案
```

1. **事实先行**：按场景模板生成一笔“完全合规”的业务事实，所有单据互相一致。
2. **注入缺陷**：每个缺陷是一个函数，声明它改什么、预期触发哪个检查项，例如：

```python
@defect("payee_mismatch", triggers=[("C-USE-004", "fail")])
def payee_mismatch(f: FactsTruth, rnd: Random) -> None:
    f.entrusted_payment.payee_name = rnd.choice(OTHER_COMPANIES)
```

3. **渲染**：每类单据至少 2 套版式（防止抽取对单一版式过拟合）；金额同时写大小写；签章用“模拟用章”红色圆章图片；
   约 20% 的页面栅格化并加噪声、轻微旋转，模拟扫描件；合同生成审批版与签署版两份（版本篡改缺陷只改签署版）。
4. **答案**：`ground_truth.json` **只由缺陷声明推出**，不运行我们的规则引擎，保证答案独立于被测系统。
   未被缺陷触发的检查项，期望结论由场景元数据给出（pass 或 not_applicable）。

### 场景文件示例 `datagen/scenarios/dev.yaml`

```yaml
seed: 20261115
cases:
  - id: dev-001
    template: liquidity_entrusted_guarantee   # 流贷 + 受托支付 + 保证担保
    defects: []
  - id: dev-002
    template: liquidity_entrusted_guarantee
    defects: [payee_mismatch]
  - id: dev-003
    template: liquidity_entrusted_mortgage
    defects: [invoice_amount_short, invoice_date_before_contract]
  - id: dev-004
    template: liquidity_entrusted_guarantee
    defects: [contract_clause_tampered]
```

### 缺陷库（与 03 章“覆盖的合成缺陷”列一一对应）

| defect | 触发 | 说明 |
|---|---|---|
| approval_expired | C-APR-001 fail | 批复有效期早于提款日 |
| condition_unmet | C-APR-002 fail | 批复要求追加保证人，但未提供 |
| over_limit | C-APR-003 fail | 提款金额超过可用额度 |
| doc_missing:<type> | C-DOC-001 fail | 删除某类单据 |
| extra_doc_missing | C-DOC-002 fail | 批复要求的决议未提供 |
| license_expired | C-DOC-003 fail | 收款方营业执照过期 |
| contract_amount_mismatch / rate_out_of_range / term_too_long | C-CON-001 fail | |
| guarantee_principal_mismatch | C-CON-002 fail | 担保合同主合同编号或主债权金额不符 |
| borrower_name_variant | C-CON-003 fail | 某份单据借款人名称写错一字 |
| contract_clause_tampered | C-CON-004 fail | 签署版改了利率或违约条款 |
| seal_missing | C-CON-005 fail | 签署页缺借款人章 |
| purpose_drift | C-USE-001 fail | 提款用途与批复用途不同 |
| invoice_item_mismatch | C-USE-002 fail | 发票品名与交易标的无关 |
| invoice_amount_short | C-USE-003 fail | 发票价税合计小于支付金额 |
| payee_mismatch | C-USE-004 fail | 收款人与卖方不同 |
| scope_mismatch | C-USE-005 fail | 收款方经营范围不含采购内容 |
| invoice_reused | C-USE-006 fail | 发票号已在登记簿中 |
| self_payment_over_threshold | C-USE-007 fail | 达到门槛却选自主支付 |
| invoice_date_before_contract | C-DATE-001 fail | |
| date_order_broken | C-DATE-002 fail | |

dev 集：4 笔全合规 + 16 笔各含 1–2 个缺陷，覆盖全部 20 个缺陷至少一次。

### 你提供的脱敏表头怎么用
- 表头按单据类型分 sheet 交来，放到 `datagen/headers/*.xlsx`。
- `datagen/headers_to_specs.py` 生成 `extraction/specs/_header_map.csv` 草稿（中文表头 → 英文 key），人工确认后：
  一方面驱动 `extraction/specs/<doc_type>.yaml`，一方面驱动渲染模板里的字段标签，保证单据长得像真实单据。

### 虚构数据规则
- 公司名：由“地名词表 + 字号词表 + 行业词表”组合，生成后与内置的常见企业名黑名单比对，命中则重来。
- 统一社会信用代码：18 位格式，**故意写错校验位**，不可能对应真实主体。
- 发票号：20 位，固定前缀 `00000`，不与真实发票号段混淆。
- 银行：统一用虚构的“示例银行”，不出现任何真实银行名称、标识与模板。
- 每页页眉写“模拟数据 · 仅供测试”水印。

## 7.3 评测指标

`evals/runner.py --split dev --mode pipeline|swarm`，输出 `evals/reports/<时间戳>-<split>-<mode>.{json,md}`。

| 指标 | 定义 | 目标（dev） |
|---|---|---|
| 分类准确率 | 单据类型预测正确的比例 | ≥ 98% |
| 字段准确率 | 抽取值与 `facts_truth` 归一化后相等的比例，按单据类型、数字/扫描分别统计 | 数字件 ≥ 97%，扫描件 ≥ 90% |
| 检查项召回率 | 应为 fail 的项被判为 fail 或 needs_human 的比例 | ≥ 0.95 |
| 检查项精确率 | 判为 fail 的项确实应为 fail 的比例 | ≥ 0.90 |
| **BLOCKER 误放行数** | 应为 fail 的 blocker 项被判为 pass 的次数 | **= 0（硬门槛）** |
| 证据页命中率 | fail 结论的证据页码与答案页码一致的比例 | ≥ 90% |
| 结论准确率 | 意见书 verdict 与 `expected_verdict` 一致的比例 | ≥ 90% |
| 每笔待人工项数 | needs_human 数 | 越少越好，但不得以误放行为代价 |
| 时延 / token | 每笔耗时、输入输出 token | 记录，用于成本说明 |

needs_human 在召回率里算“查出来了”（交给人也是正确处置），但单独统计，避免系统靠“全部交人工”刷召回。

**蜂群 vs 基线**：同一 split 分别跑 pipeline 与 swarm，报告里给出差异表：
蜂群多查出的问题、蜂群消掉的误报（通过调查发现是抽取错误）、待人工项数变化、额外成本。

## 7.4 评测执行器要点

- 先跑抽取并缓存，再跑审核；抽取缓存键 `(sha256, doc_type, spec_version, model)`，保证两种模式输入一致。
- 每次运行记录 git commit、模型名、口径版本、提示词文件 hash，写进报告头部。
- `make eval` 失败条件：BLOCKER 误放行 > 0，或任一指标比 `evals/baseline.json` 下降超过 2 个百分点。
- test split 的报告只允许生成一次；`evals/runner.py` 检测到 `data/test/.opened` 已存在时拒绝再次运行，除非显式加 `--i-know-this-is-final`。

## 7.5 当前实现与验收边界（2026-10-22）

本轮先完成无需模型配置的本地流程。上文的扫描精度、蜂群差异和演进收益仍是验收目标，不能当作已实现能力。

- `python -m datagen.generate` 生成 dev 20、test 10、evolution 6，共 36 笔、392 份数字 PDF。每份一页，覆盖两种字段布局，金额附中文大写，页眉明确标识模拟数据。合同绘制两枚模拟印章和模拟签名字形；这些图形只是测试输入，系统不把其文字标签当作视觉识别结果。
- 本轮生成的是固定保证担保场景，不是完整的多品种、抵押、多页、扫描、噪声旋转数据集。11 种单据抽取规格均已定义；抵押规格尚无独立合成场景。已有两种布局共用中文字段标签，因此 100% 抽取率只表示这些受控样本上的正确率。
- `facts_truth.json` 暂采用 `document-field-values-v1`，保存逐文件、逐字段的生成原值。它不提供给审核系统。运行时只从 `docs/` 读取材料，解析中文文字及坐标，再按规格抽字段、组装 `CaseFacts`。`manifest.json` 只供分类评分，`ground_truth.json` 只供检查评分；答案由独立缺陷声明生成，不调用规则引擎。
- `case.json` 记录明确的审核日和演示门槛；生产入口须由服务端覆盖口径。发票历史登记单独放在 `evaluation_context.json`，只由评测器作为外部登记簿夹具注入，材料导入器不读取它，也不接受 `case.json` 中的登记簿或发票后补开关。
- `key_clauses.第一条`、`items.0.name`、`conditions_text.0` 等字段路径承载复合事实；叶子值保持标量，组装时转换为字典/列表。当前 YAML 仅定义一条批复条件和一个发票品名，尚未实现任意多行明细自动扩展。
- 解析器对没有文字层的 PDF 页及图片明确报告需 OCR，不生成虚构文字。没有 OCR/视觉服务时，签章事实为未知，审核转人工。缓存位于受控的 `var/extraction/`，键包含源文件 SHA256、单据类型、规格内容哈希、规则抽取器版本，读取时重新绑定当前案件证据 ID。
- test 集开发期间未读取或评测。最终运行必须明确传入 `--i-know-this-is-final`，按 `.opened-pipeline` / `.opened-swarm` 分别原子锁定一次，`.opened` 作为总封存标记；不会用一次性总锁阻止第二种模式的首次评测。当前未配置真实模型，`--mode swarm` 会报未配置，绝不把 pipeline 结果更名为蜂群结果。
- evolution 六笔仅为预置材料，不代表已完成 E1–E6 口径学习与效果验证。

### 本轮 dev 测量值

本地 pipeline 实际从 218 份数字 PDF 提取 1927 个声明字段，分类与字段各自全部匹配独立答案。字段分母包括规格声明且生成器实际写入的标量字段；不含 180 个未测视觉签章字段，不含尚未生成的扫描件，也不代表未知版式的字段覆盖率。缺件不计为“抽取成功”，由材料检查单独评价。

28 个应失败检查中，23 个被确定性判为失败，5 个因语义或视觉能力未配置转人工，因此按上文“失败或转人工算发现”的定义，召回为 28/28；失败精确率为 23/23，BLOCKER 误放行为 0。24 条有页码标准答案的异常证据均命中预期单据类型及页码；目前单据均为单页，这不证明多页证据定位准确率。

最终意见书结论准确率为 **0/20**：每案均存在未裁决签章，确定性 `derive_verdict` 返回提交人工，而独立标准答案保留业务应有结论。平均每案待人工发现 9.25 条，按检查项聚合为 1.25 项；其中 9 条来自三份签署合同各三个签章字段，额外 0.25 来自未配置模型的语义差异。系统没有为提高指标修改真值或伪造自动放行。

完整报告位于 `evals/reports/`，包含每案分子/分母、逐项状态、未测范围、代码提交状态、提示词与规格哈希。回归基线保存已测值，扫描精度为 `null`。每次运行还对 BLOCKER 误放行及检查项未覆盖执行失败门禁。

验证已包括：源 PDF 真实文本与坐标、答案文件禁止读取、数字/中文大写金额的属性测试、源文件与缓存复现、扫描图片 PDF 保守转人工、坐标旋转、最终测试模式独立锁。已渲染并人工查看 dev-001 签署借款合同、dev-002 授信批复、dev-020 发票，检查中文、水印、金额大写与签署区布局。

### 材料输入与证据边界加固

本地材料加载统一限制为最多 100 份、总计 100 MB、单件 40 MB；单 PDF 最多 100 页，整案最多 300 页，元数据最多 64 KB。PDF 在文本抽取前使用已安装的 PDFium 检查加密、页数、页尺寸、字符数、对象数和嵌入图片像素；独立 PNG/JPEG 也验证实际格式、损坏与像素。图片单张最多 2500 万像素，页图渲染最多 2000 万像素，渲染比例上限为 3。无 OCR 依赖被引入。

加密、损坏、超限、越界文本及不一致的 PDF 页坐标系以明确的材料输入错误拒绝。每条可用文字证据须为有限的页内坐标；已新增真实双页 PDF 测试，确认第二页字段保留页码 2 及正确位置。这些检查验证来源与几何关系，不等于证明 OCR 字层与图像语义一致。对特殊裁切或解析器坐标解释不一致的 PDF，要求先规范化再导入，不猜测坐标。

原生解析库仍运行在本地应用进程内。本轮限额可以约束常见大文件、超大图片及复杂材料，不构成恶意 PDF 的完整沙箱；独立受限工作进程及强制 CPU/内存超时仍属后续生产加固范围。

PDFium 官方文档明确禁止跨线程并发调用，即使处理的是不同文档。因此 `parsing/pdfium_runtime.py` 提供进程共享的 `RLock`，预检与渲染从原生文档打开到页面、位图、文档全部关闭均在同一锁内；渲染调用预检时可重入。线程池混合预检/渲染回归使用四个线程和真实 PDF，并检查原生对象生命周期没有重叠。依据：[pypdfium2 线程安全说明](https://pypdfium2.readthedocs.io/en/stable/python_api.html#incompatibility-with-threading)。
