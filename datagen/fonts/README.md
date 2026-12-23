当前数字 PDF 合成器使用 ReportLab 的 `STSong-Light` Unicode CID 字体，不复制系统字体或第三方字体文件。该方案支持中文文本提取，渲染端需支持标准 PDF 亚洲字体映射。本轮已使用 pypdfium2 渲染检查。后续跨环境发布可改用经许可证核查的 Noto Sans SC 嵌入字体；不能把字体下载依赖伪装成已经完成。
