"""Copy only bounded, validated material bytes; never ingest uploaded metadata or answers."""

import json
import shutil
import stat
from datetime import date
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

from loanreview.parsing.limits import DEFAULT_LIMITS, preflight_pdf, validate_image

ALLOWED = {".pdf", ".png", ".jpg", ".jpeg"}


def validate_folder(folder: Path) -> dict:
    files = sorted((folder / "docs").iterdir())
    if not 1 <= len(files) <= 60:
        raise ValueError("材料包不能为空，且最多60份材料")
    pages = size = 0
    for file in files:
        if file.is_symlink() or not file.is_file() or file.suffix.lower() not in ALLOWED:
            raise ValueError("材料包只接受 PDF、PNG、JPEG 普通文件")
        size += file.stat().st_size
        if size > DEFAULT_LIMITS.max_case_bytes:
            raise ValueError("解压后的材料总大小超过100MB")
        if file.suffix.lower() == ".pdf":
            pages += len(preflight_pdf(file))
        else:
            validate_image(file)
            pages += 1
        if pages > DEFAULT_LIMITS.max_case_pages:
            raise ValueError("单案材料页数超过300页")
    return {"documents": len(files), "pages": pages}


def unpack(source: Path, folder: Path, filename: str) -> dict:
    docs = folder / "docs"
    docs.mkdir(parents=True)
    suffix = Path(filename).suffix.lower()
    if suffix in ALLOWED:
        shutil.copyfile(source, docs / ("material" + suffix))
    elif suffix == ".zip":
        try:
            with ZipFile(source) as archive:
                entries = archive.infolist()
                if len(entries) > 300:
                    raise ValueError("ZIP 条目超过300项")
                seen, total = set(), 0
                for entry in entries:
                    path = PurePosixPath(entry.filename)
                    mode = entry.external_attr >> 16
                    if (
                        path.is_absolute()
                        or ".." in path.parts
                        or "\\" in entry.filename
                        or ":" in entry.filename
                        or stat.S_ISLNK(mode)
                        or (mode and stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR})
                    ):
                        raise ValueError("ZIP 含不安全路径、链接或特殊文件")
                    if entry.flag_bits & 1:
                        raise ValueError("不支持加密 ZIP")
                    if entry.is_dir():
                        continue
                    if path.suffix.lower() not in ALLOWED:
                        raise ValueError("ZIP 内含非材料文件，只允许 PDF、PNG、JPEG")
                    if path.name in seen:
                        raise ValueError("ZIP 中材料文件名重复")
                    seen.add(path.name)
                    total += entry.file_size
                    if (
                        entry.file_size > DEFAULT_LIMITS.max_file_bytes
                        or total > DEFAULT_LIMITS.max_case_bytes
                        or entry.file_size > max(1024 * 1024, entry.compress_size * 300)
                    ):
                        raise ValueError("ZIP 大小或压缩比例超过安全限制")
                    with archive.open(entry) as incoming, (docs / path.name).open("wb") as output:
                        copied = 0
                        while chunk := incoming.read(1024 * 1024):
                            copied += len(chunk)
                            if copied > DEFAULT_LIMITS.max_file_bytes:
                                raise ValueError("单份材料超过40MB")
                            output.write(chunk)
        except BadZipFile as exc:
            raise ValueError("无效或损坏的 ZIP") from exc
    else:
        raise ValueError("仅支持 ZIP、PDF、PNG、JPEG 上传")
    return validate_folder(folder)


def copy_materials(source: Path, destination: Path, review_date: date) -> dict:
    docs = destination / "docs"
    docs.mkdir(parents=True)
    source = source.resolve()
    for file in (source / "docs").iterdir():
        if file.is_symlink() or not file.is_file() or file.suffix.lower() not in ALLOWED:
            raise ValueError("预置材料目录中存在不支持的文件")
        shutil.copyfile(file, docs / file.name)
    result = validate_folder(destination)
    (destination / "case.json").write_text(json.dumps({"review_date": review_date.isoformat()}))
    return result
