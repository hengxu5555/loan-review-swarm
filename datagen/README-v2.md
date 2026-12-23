# 新版合成材料生成与验证

对应 `specs/60-evals` 的 EVL-T1–T4。材料仅供本地开发，全部名称、号码、签章图形和审核员答复均为程序合成；没有真实客户数据、人工标注或模型效果声明。原 `datagen.generate`、`data/dev` 与 `data/evolution` 保持兼容。

```sh
PYTHONPATH=src:. uv run python -m datagen.build --out data/v2
PYTHONPATH=src:. uv run python -m datagen.build --out /tmp/loanreview-v2 --split dev --only dev-001,dev-002
uv run pytest -q tests/unit/test_datagen_v2.py tests/integration/test_datagen_v2_repro.py
```

默认只生成 dev 20 笔和 evolution 6 笔。CLI 不提供封存集选项；API 也拒绝任何其他 split。输出目录不可使用旧 `data` 根，已有案件目录只有明确标记为 v2 时才允许重建。

## 材料与独立答案

每笔包含中性名称的 `docs/01.pdf` 等，以及以下 JSON：

- `manifest.json`：`synthetic=true`、固定 `review_date`、种子，以及每份物理文件的 `file/doc_id/doc_type/version/pages/scanned_pages/layout/appended_docs/sha256`。夹带决议记录逻辑单据 ID 和实际起止页；没有额外的独立决议文件。
- `facts_truth.json`：直接符合 `CaseFacts` 的理想业务值，标量事实没有抽取证据。逻辑附件带 `source_doc_id/source_pages/source_order`，与物理父文件共用哈希，保留原始页码。批复条件的必需 Evidence 仅记录渲染原文和页码，没有虚构坐标或行号。仅允许显式 L1/合成预置读取，业务工具不能用它预填字段。
- `render_log.json`：`{file: {field_key: [{page,line_text,doc_id,doc_type,...}]}}`。明细和条款使用原子路径，例如 `items.0.name`；复合字段评分可合并同前缀条目。签章条目标注 `kind=visual_truth`、实际绘制区域和 `present`，只表示生成器理想可见性答案，不是 OCR、模型检测或真伪鉴定。
- `ground_truth.json`：`GroundTruthV2`，包含全部 20 项期望、`human_ok`、条件、缺件、固定审核日、陷阱、模拟审核员覆盖答复与演进期望。没有发票的逐发票检查标为不适用，由材料齐全和支付覆盖检查报告缺件。
- `evaluation_context.json`：只供隔离评测注入的模拟发票登记簿和门槛，不能作为普通上传材料中的权威登记来源。
- `scenario.json`：完整种子、模板、缺陷、陷阱和 E1–E6 演进声明，便于审计。

生成流程为场景→一致业务模板→声明缺陷→陷阱→PDF→扫描→答案。答案只依赖声明和场景；生成器不调用被测规则、语义判定器或智能体。规则与声明有分歧时应报告差异，不能用规则输出重写答案。`datagen.truth.truth_fields` 是评测专用标量路径映射辅助函数。

## 覆盖与版式

三个模板覆盖流贷受托保证、流贷受托抵押、低于模拟门槛的自主保证。公司名采用模拟前缀、虚构词和编号组合并检查排除词；统一社会信用代码刻意使用错误校验位；账号为 `000000` 前缀的 19 位数字，发票号为 `00000` 前缀的 20 位数字；银行字段统一为“示例银行”。

11 类单据共用两个结构不同的渲染器：A 为连续标签表单，B 为左右分栏表格。各类型均真实生成两版，中文、所有字段值、页眉水印和签署区均做读回核验。共用渲染器替代 22 个重复薄模块，业务字段与标签仍按单据类型加载。

dev 的 4 笔合规与 16 笔缺陷场景包含 22 个命名缺陷，覆盖全部 20 项检查。六个陷阱均改变材料本身：决议追加到合同末两页、姓名区域加重扫描噪声、金额大小写冲突、近义品名、淡章扫描、两个版本均为 12 页的分散合同。大小写冲突以真实的大写金额为业务真值，并保留两处原文日志。

扫描页通过 150 dpi 栅格化、固定种子的 ±1.5° 旋转、高斯噪声及 JPEG 70 压缩产生，再写为仅含图像的 PDF 页；数字页保留文本层。扫描没有隐藏 OCR 文本。噪声不保证特定 OCR 引擎必然误识别，不能把陷阱声明当作实测错误率。

## 实测证据与边界

`evidence/v2-generation.json` 记录本机验证：26 笔、283 份 PDF、307 页，57 页扫描（18.57%）；11 类均有两版；2487 条数字页渲染日志原文匹配。两个独立目录的 439 个产物 SHA256 全部一致。31 项新测试通过，schema 严格类型检查及 Ruff 通过。

已直接检查渲染的 A 版扫描批复、B 版淡章扫描合同和 B 版数字抵押合同，中文与水印可读、无裁切和重叠。此证明生成/扫描/版式/真值契约，不代表 L1 或全团队准确率、真实模型效果、人工标注一致性或通用版式签章能力。六角色在夹带文件拆分与扫描录入方面的实际能力仍需由独立评测报告展示。

## 单角色预置与附件运行接口

`harness.seed.seed_case(repo, case_id, seed)` 只允许全新单案件、单运行的隔离库，要求显式 `synthetic=true`、`truth_mode=true`、`source_case_id`、`facts` 与 `stage`（after_docs / after_conditions / after_review）。已有任何分类、字段、提交、条件或结论均拒绝覆盖；所有预置提交标记 `SYNTHETIC_SEED`。after_review 实际执行本地检查再起草意见书，不读取期望结论造 Finding，拒绝启用模型和 VLM OCR。历史发票登记的来源案件号保持原样，不能误映射为当前案件。

普通运行由 `doc_classify(..., pages=[2,3])` 显式建立分页附件，需要分类证据位于声明页；不会读取答案自动发现附件。父分类、字段和全部原文保留，子短号追加且稳定；子读取、搜索、引用、签章及条款范围限定在原始授权页。相同页范围与分类重复提交幂等，重叠分类拒绝。

视觉 OCR 仅在显式 backend=vlm 时装配，按当前案件绑定固定运行；请求前校验运行、案件状态和预算，返回成本归原运行，即使响应期间已启动新运行。回归使用 MockAdapter/MockTransport，不表示真实外部模型已运行。数据、预置、附件、VLM绑定与既有文档字段的相关集合共 70 passed，规定的 schema/rules/policy 类型检查覆盖 24 个源文件并通过。
