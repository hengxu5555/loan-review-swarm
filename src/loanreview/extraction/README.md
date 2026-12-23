# 本地文档处理接口

`ingest.loader.load_case_bundle(path, case_id=None, review_date=None, *, limits=..., ocr_adapter=None, seal_config=None, llm_client=None)` 返回 `ParsedCase(facts, documents, blocks, fields, warnings)`。`load_case` 保留相同的三个可选适配参数并只返回 `CaseFacts`。默认不启用 OCR、视觉存在性检测或模型抽取，旧调用行为不变。

## 可选本地 OCR

显式传入 `TesseractOCR(language="chi_sim", tessdata_dir="var/tessdata", executable="tesseract", timeout_seconds=30)` 后，只对无文字层 PDF 页或 PNG/JPEG 运行本机 Tesseract，PDF 先按 2 倍尺寸渲染。识别过程不会自动下载或调用云端。当前开发机有 Tesseract 5.5.3，项目本地目录已显式安装中文模型；其他环境缺少语言数据时明确告警并保留人工处理，不自动替换语言。使用 LSTM 引擎和显式 TSV 输出参数，不依赖自定义 tessdata 目录额外具有 `configs/tsv` 文件。

适配器遵循 `parsing.ocr.OCRAdapter`：`recognize(image_path, doc_id, page, page_size_pt) -> list[TextBlock]`。TSV 词框转换为统一左上原点 pt；每行采用最低词置信度，字段置信度再继承该值。图片有可信范围内的 DPI 时换算 pt，否则按 72 DPI 的逻辑页面表示。识别失败、超时或空结果保留告警。缓存键包含真实文字块及置信度哈希，避免启停 OCR 或改变识别输出后复用旧字段。

TSV 格式依据 [Tesseract 官方文档](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage#tsv-output)。输出文本/词数有页面限制；无效 TSV、重复 block ID、空区域、越界坐标或过量文本均不进入事实。原始 Tesseract 置信度没有在信贷数据上校准，不能作为扫描准确率。

### 中文模型来源与复现

[官方说明](https://tesseract-ocr.github.io/tessdoc/Data-Files.html)列出的 `tessdata_fast` 简体中文 LSTM 模型使用 [Apache-2.0 许可证](https://github.com/tesseract-ocr/tessdata_fast/blob/87416418657359cb625c412a48b6e1d6d41c29bd/LICENSE)。这里只下载公开模型，材料全程留在本机。二进制模型保存在忽略目录 `var/tessdata`，未复制第三方源码。

- 固定 revision：`87416418657359cb625c412a48b6e1d6d41c29bd`
- 模型：[chi_sim.traineddata](https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/87416418657359cb625c412a48b6e1d6d41c29bd/chi_sim.traineddata)，2,469,156 字节
- SHA256：`a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730`
- LICENSE SHA256：`cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30`
- 本机同时保留 `var/tessdata/LICENSE` 和 `source.json` 来源记录。

其他机器需显式下载上述固定地址、校验哈希，并保留 LICENSE。设置 `OCR_BACKEND=tesseract`、`OCR_LANGUAGE=chi_sim`、`OCR_TESSDATA_DIR=var/tessdata`。若请求 `chi_sim+eng`，同一目录还必须有已安装的 `eng.traineddata`，系统不会隐式切换到全局目录。

实际扫描冒烟使用自生成中文发票转成纯图片 PDF，重新渲染后由本机 Tesseract 识别，没有文字层回退。4 个字段（号码、日期、价税合计、购方名称）均与预先写入的字面值一致，置信度依次约 0.902、0.821、0.880、0.907，证据引用扫描页对应区域。日期只移除分隔符两侧 OCR 空格，不拼接破损数字。这是 **1 页、4 字段功能冒烟**，不能推算规格要求的扫描件 ≥90% 准确率；正式扫描测试集尚未建立。运行 `pytest tests/unit/test_ocr_visual.py` 可复现，模型未安装的环境会跳过真实中文用例并显示原因。

## 可选模型抽取兜底

显式传入 `llm.structured.StructuredClient` 后，`llm_fallback.extract_missing_fields` 只补规则完全未输出的规格字段。规则已有值、低置信度值和 null 均不覆盖。签章字段及视觉字段永远不发给此文本模型。模型只能返回 `field_key/block_id/value/confidence`，服务端按当前原文绑定 doc/page/bbox，不采信模型自报坐标。

`value` 必须是单一 block 内可验证的完整原文字串，字段标签后只接受冒号、为、是、约定为、确定为、记载为等明确连接形式。金额/日期由确定性代码规范化；不允许计算、拼接、缩写数字、丢失金额单位或引用同段其他字段的值。同字段有冲突来源、重复建议、未知 key、未知 block 或非原文内容时拒收。任意无标签语义推断及跨段推断继续保留未知。

模型输入限制为 256 个 block / 48,000 字符，每个 block 最多 2,000 字符。模型缓存按来源哈希、实际文本、允许字段、模型和提示词隔离；每次命中仍重新核验原文和绑定当前坐标。模型结果不写入规则缓存，关闭模型后不会混入历史模型结果。模型或计量不可用时保留缺失值和告警。回归使用 HTTP mock transport，无实际模型端点请求。

## 签章区域的图像可见性

`SealDetectionConfig(layout_id, regions, min_confidence=.8, layout_confirmed=False)` 由服务端提供；`SealRegion(field_key, page, box)` 的 box 是页面内归一化矩形。上传材料中的元数据不能指定区域。未确认版式、没有区域、低分辨率、污损或不明确的图形保持未知。

启用后，系统检查页面图像区域内的红色连通环形轮廓或连续非直线深色笔画；明确空白的已配置区域返回未见标记。单纯红色文字不能作为印章证据。每个结果都引用原文档页码和区域 bbox，`extractor="vision"`，并明确说明**只判断可见标记，不验证真伪、签署人身份或法律效力**。服务端只能在已确认定位的版式上启用，否则应人工复核。

`synthetic_demo_seal_config()` 仅适用于仓库当前 A4 合成模板。它应只传给服务端已知的合成样例导入，不能作为普通上传材料的默认模板。该配置不读取任何答案文件。

独立开发集评测运行 `PYTHONPATH=src .venv/bin/python -m evals.visual`，只处理 `data/dev`，报告使用 `mode=pipeline / profile=synthetic_visual`，不覆盖默认 baseline。当前 20 案的 60 份签署合同共 180 个区域均可测、180/180 正确、未知 0、把缺失误判可见 0；其中仅有 1 个故意缺章区域。标准字段真值尚未包含签章，评测专用标注来自固定合成渲染器约定和场景缺陷声明，且仅在系统读取真实 PDF 后用于计分；显式未知标注不计错误。此配置下整案结论准确率 16/20，仍有未配置模型或口径造成的待人工项。数字模板结果不能外推到真实签署、鉴真、低质扫描或自然笔迹。

## 多页与明细

所有 PDF 页均保留独立页码及坐标。规格的 `repeating_fields` 通过标签匹配产生 `items.{index}.name`、`items.{index}.amount_with_tax`、`conditions_text.{index}`、`key_clauses.{label}`；编号支持阿拉伯数字或中文数字，明细上限 200。相同编号冲突降低置信度，不能静默择一。批复无编号的重复“放款前提条件”按出现顺序保留。当前支持带标签明细，不宣称任意表格或跨页断句自动恢复。

只有严格匹配“放款前提供股东会/董事会决议”的条件可确定性绑定材料检查，且保留来源置信度。带否定、多个要求或其他语义的条件保留人工/模型解释路径。
