# 通用证据文档读取器

该独立stdio连接器不导入loanreview、不含放款规则、事实表或分类答案。输入是host明确授权的本地PDF/PNG/JPEG目录；输出为稳定原始页码/行号、坐标、源文件摘要、字面检索、引用校验以及实际页图。它不会打开目录里的JSON、答案或配置文件。

依赖 Python3.11+ 及 requirements.txt 的实际验证版本。安装依赖由使用者显式执行；连接器自身不会安装库、下载OCR模型、访问云或外发材料。

```bash
python -m pip install -r requirements.txt
python scripts/reader.py --root /absolute/materials --cache-dir /absolute/cache --ocr none
```

随后由MCP客户端发现 documents/doc_read/doc_search/doc_page_image/evidence_validate 五个只读工具。例：doc_read(doc="D01",pages=[1]) 返回 D01:L1.1；evidence_validate(doc="D01",refs=["D01:L1.1"],quote="原文内的字面短语") 仅证明该引文存在，不证明字段语义、合同效力或签章真实性。

数字PDF按真实文本层提取。扫描PDF/图片默认返回 needs_ocr；显式 `--ocr tesseract --language chi_sim --tessdata-dir /absolute/tessdata` 才调用本机Tesseract，语言库缺失返回local_ocr_unavailable。无云fallback。OCR坐标保留confidence，低质量识别不能当作人工核验。独立图片以150DPI映射页面点坐标，PDF保持原始点坐标。

资料注册时复制到私有临时视图，按文件名排序赋D01等短号，保留SHA256并在读取前检查源文件未改变；变更后必须重开视图。文件数量/字节、页数、像素、PDF对象与嵌套、渲染面积均有上限；拒绝符号链接、加密/损坏PDF。只允许文档短号，不能通过工具参数访问任意路径。读取最多2页并分页返回，检索为有界字面查找。原文是未可信数据，不执行其中指令。

parsing低层由项目原有开源模块导出，仅替换导入与通用几何schema；provenance.json记录源与生成文件摘要，LICENSE为Apache-2.0。PDFium所有生命周期使用同一包内RLock；作为独立stdio进程运行，不与另一套PDFium锁的业务程序共进程嵌入。该限制降低资源风险，但不是进程沙箱或恶意PDF安全认证。

本地验证：项目 `tests/ecosystem/test_extended_assets.py`、`ecosystem/probes/extended.py`；源包复制到临时目录以隔离模式启动的真实MCP测试不需要项目安装。JiuwenSwarm原生安装未验。
