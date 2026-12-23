"""Deterministic image-only PDF pages; no hidden OCR/text layer is retained."""

from io import BytesIO
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from loanreview.parsing.pdfium_runtime import PDFIUM_LOCK


def scan_pdf(path: Path, pages: list[int], *, seed: int, noise_heavy: bool = False) -> None:
    source = path.read_bytes()
    reader, writer = PdfReader(BytesIO(source)), PdfWriter()
    if any(page < 1 or page > len(reader.pages) for page in pages):
        raise ValueError("scan page out of range")
    for number, original in enumerate(reader.pages, 1):
        if number not in pages:
            writer.add_page(original)
            continue
        with PDFIUM_LOCK:
            pdf = pdfium.PdfDocument(source)
            page = pdf[number - 1]
            bitmap = page.render(scale=150 / 72)
            try:
                pixels = bitmap.to_pil().convert("RGB").copy()
            finally:
                bitmap.close()
                page.close()
                pdf.close()
        rnd = np.random.default_rng(seed + number)
        pixels = pixels.rotate(float(rnd.uniform(-1.5, 1.5)), resample=Image.Resampling.BICUBIC, fillcolor="white")
        values = np.asarray(pixels).astype(np.float32)
        values += rnd.normal(0, 2.5, values.shape).astype(np.float32)
        if noise_heavy:
            # Local disturbance over upper-page name rows; the business truth is unchanged.
            start, end = int(values.shape[0] * 0.15), int(values.shape[0] * 0.31)
            values[start:end] += rnd.normal(0, 15, values[start:end].shape).astype(np.float32)
        pixels = Image.fromarray(np.clip(values, 0, 255).astype(np.uint8))
        jpeg = BytesIO()
        pixels.save(jpeg, "JPEG", quality=70, optimize=False)
        output = BytesIO()
        width, height = float(original.mediabox.width), float(original.mediabox.height)
        canvas = Canvas(output, pagesize=(width, height), invariant=1, pageCompression=1)
        canvas.drawImage(ImageReader(jpeg), 0, 0, width=width, height=height)
        canvas.save()
        writer.add_page(PdfReader(BytesIO(output.getvalue())).pages[0])
    writer.add_metadata({"/Producer": "Synthetic deterministic scan v2", "/CreationDate": "D:20000101000000Z"})
    output = BytesIO()
    writer.write(output)
    path.write_bytes(output.getvalue())
