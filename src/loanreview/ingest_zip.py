"""Bounded archive import. Only material files enter the application."""

import stat
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

MAX_ARCHIVE = 40 * 1024 * 1024
MAX_UNPACKED = 100 * 1024 * 1024
MAX_FILES = 100
ALLOWED = {".pdf", ".png", ".jpg", ".jpeg"}


def unpack_materials(archive: Path, destination: Path) -> None:
    if archive.stat().st_size > MAX_ARCHIVE:
        raise ValueError("ZIP 超过 40 MB 限制")
    try:
        with ZipFile(archive) as z:
            entries = z.infolist()
            if len(entries) > MAX_FILES * 3:
                raise ValueError("ZIP 条目过多")
            total, count = 0, 0
            files: list[tuple[object, str]] = []
            names: set[str] = set()
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if path.is_absolute() or ".." in path.parts or "\\" in entry.filename or ":" in entry.filename:
                    raise ValueError("ZIP 包含不安全的路径")
                mode = entry.external_attr >> 16
                if stat.S_ISLNK(mode) or (mode and stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}):
                    raise ValueError("ZIP 不允许链接或特殊文件")
                if entry.flag_bits & 1:
                    raise ValueError("不支持加密 ZIP")
                total += entry.file_size
                if total > MAX_UNPACKED or entry.file_size > MAX_ARCHIVE:
                    raise ValueError("ZIP 解压大小超过限制")
                if entry.file_size > max(1024 * 1024, entry.compress_size * 300):
                    raise ValueError("ZIP 压缩比例异常")
                if entry.is_dir() or path.suffix.lower() not in ALLOWED:
                    continue
                if path.name in names:
                    raise ValueError("材料文件名重复")
                count += 1
                if count > MAX_FILES:
                    raise ValueError("材料不能超过100份")
                names.add(path.name)
                files.append((entry, path.name))
            if not files:
                raise ValueError("ZIP 中未找到 PDF 或图片材料")
            docs = destination / "docs"
            docs.mkdir(parents=True, exist_ok=True)
            for entry, name in files:
                with z.open(entry) as src, (docs / name).open("wb") as out:
                    copied = 0
                    while chunk := src.read(1024 * 1024):
                        copied += len(chunk)
                        if copied > MAX_ARCHIVE:
                            raise ValueError("材料超过大小限制")
                        out.write(chunk)
    except BadZipFile as exc:
        raise ValueError("无效的 ZIP 文件") from exc
