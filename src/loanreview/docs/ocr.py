"""Explicit local OCR with source/model-isolated line caching; no cloud fallback."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from loanreview.parsing.ocr import OCRAdapter, OCRUnavailable

from .lines import Line


def ocr_page(
    image: Path,
    doc_id: str,
    doc: str,
    page: int,
    page_size: tuple[float, float],
    adapter: OCRAdapter | None,
    cache_dir: Path,
) -> list[Line]:
    if adapter is None:
        raise OCRUnavailable("本地OCR未配置，扫描页需要人工转写")
    key = sha256((sha256(image.read_bytes()).hexdigest() + adapter.fingerprint + str(page_size)).encode()).hexdigest()
    target = cache_dir / f"{key}.json"
    if target.is_file():
        records = json.loads(target.read_text())
    else:
        blocks = adapter.recognize(image, doc_id, page, page_size)
        if len(blocks) > 50000 or sum(len(block.text) for block in blocks) > 200000:
            raise OCRUnavailable("OCR文本超过页面上限")
        records = []
        for block in sorted(blocks, key=lambda value: (value.bbox.y0, value.bbox.x0)):
            if (
                block.doc_id != doc_id
                or block.page != page
                or block.source != "ocr"
                or block.bbox.x1 > page_size[0]
                or block.bbox.y1 > page_size[1]
                or block.bbox.x0 >= block.bbox.x1
                or block.bbox.y0 >= block.bbox.y1
            ):
                raise OCRUnavailable("OCR证据不属于当前可见页面")
            records.append({"text": block.text, "bbox": block.bbox.model_dump(), "confidence": block.confidence})
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", dir=target.parent, delete=False) as stream:
            json.dump(records, stream, ensure_ascii=False)
            temporary = Path(stream.name)
        temporary.replace(target)
    return [
        Line(ref=f"{doc}:L{page}.{i}", doc_id=doc_id, page=page, number=i, source="ocr", **record)
        for i, record in enumerate(records, 1)
    ]
