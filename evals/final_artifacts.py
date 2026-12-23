"""Reserved final-evaluation artifacts and answer-free runtime input views.

Only the trusted evaluation host imports this module. Ordinary artifact loaders,
generators and production case registration retain their sealed-data rejection.
Callers pin one FinalManifest for the attempt and pass it to every later call.
No directory is inspected before the clock and reservation preconditions pass.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from evals import final
from loanreview.schemas import CaseFacts
from loanreview.schemas.evaluation import GroundTruthV2
from loanreview.schemas.facts import InvoiceRegistryEntry

MAX_JSON_BYTES = 4 * 1024**2
MAX_PDF_BYTES = 50 * 1024**2
MAX_CASE_BYTES = 200 * 1024**2
MAX_FILES = 60
REQUIRED = frozenset({"manifest.json", "facts_truth.json", "ground_truth.json", "render_log.json"})
OPTIONAL = frozenset({"evaluation_context.json", "scenario.json"})
_CASE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_CHECKS = {f"C-{group}-{number:03}" for group, count in (
    ("APR", 3), ("DOC", 3), ("CON", 5), ("USE", 7), ("DATE", 2)) for number in range(1, count + 1)}


class FinalGroundTruth(GroundTruthV2):
    """Final-only extension; the normal v2 schema still rejects this split."""

    split: Literal["test"]


class FinalCaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    case_id: str
    files: dict[str, str]


class _PackageManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_name: Literal["synthetic-final-manifest-v1"] = Field(alias="schema")
    synthetic: Literal[True]
    split: Literal["test"]
    revision: str
    cases: list[FinalCaseManifest] = Field(min_length=1, max_length=50)


@dataclass(frozen=True)
class FinalManifest:
    revision: str
    sha256: str
    cases: tuple[FinalCaseManifest, ...]

    @property
    def case_ids(self) -> tuple[str, ...]:
        return tuple(case.case_id for case in self.cases)


@dataclass(frozen=True)
class ReviewInputView:
    case_id: str
    case_dir: Path
    source_hashes: dict[str, str]
    provenance: dict[str, Any]


def _error(code: str, message: str) -> final.FinalGuardError:
    return final.FinalGuardError(code, message)


def _preconditions(reservation: final.FinalReservation) -> None:
    # The trusted guard's injectable clock is also used here. There is no CLI
    # clock override, nor a loader flag that bypasses the freeze date.
    instant = final.utc_now()
    if (instant.tzinfo is None or instant.utcoffset() is None
            or instant.astimezone(final.FREEZE_ZONE).date() < final.FREEZE_DATE):
        raise _error("before_freeze", "冻结前不得读取封存目录或材料")
    if type(reservation) is not final.FinalReservation:
        raise _error("invalid_reservation", "必须提供一次性守卫返回的领取记录")
    try:
        opened = datetime.fromisoformat(reservation.opened_at)
        if (opened.tzinfo is None or opened.utcoffset() is None or opened > instant
                or opened.astimezone(final.FREEZE_ZONE).date() < final.FREEZE_DATE):
            raise ValueError("invalid opened_at")
    except (TypeError, ValueError) as exc:
        raise _error("invalid_reservation", "领取记录的冻结时间无效") from exc
    if not re.fullmatch(r"(?:git:[0-9a-f]{40}|source-sha256:[0-9a-f]{64})", reservation.revision):
        raise _error("invalid_reservation", "领取记录未绑定冻结版本")


def _real_path(path: Path) -> Path:
    target = path.expanduser().absolute()
    if target.resolve() != target:
        raise _error("unsafe_path", "路径不能含符号链接或父目录跳转")
    return target


def _relative(value: str) -> tuple[str, ...]:
    parts = PurePosixPath(value).parts
    if (not value or "\\" in value or "\x00" in value or PurePosixPath(value).is_absolute()
            or not parts or any(part in {"", ".", ".."} for part in parts)
            or "/".join(parts) != value):
        raise _error("unsafe_path", "索引路径必须是规范的相对路径")
    return parts


@contextmanager
def _directory(parent_fd: int, name: str):
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except OSError as exc:
        raise _error("unsafe_path", "目录缺失、不是普通目录或存在链接") from exc
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def _read(parent_fd: int, relative: str, limit: int) -> bytes:
    parts = _relative(relative)
    descriptor = os.dup(parent_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
        try:
            before = os.fstat(file_fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise _error("unsafe_path", "只允许未链接的普通文件")
            if before.st_size > limit:
                raise _error("artifact_limit", "封存文件超过大小上限")
            chunks, count = [], 0
            while True:
                chunk = os.read(file_fd, min(1024**2, limit + 1 - count))
                if not chunk:
                    break
                count += len(chunk)
                if count > limit:
                    raise _error("artifact_limit", "封存文件读取超过大小上限")
                chunks.append(chunk)
            after = os.fstat(file_fd)
            if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) or count != before.st_size:
                raise _error("artifact_changed", "封存文件在读取期间发生变化")
            return b"".join(chunks)
        finally:
            os.close(file_fd)
    except OSError as exc:
        raise _error("unsafe_path", "封存文件缺失或路径包含链接") from exc
    finally:
        os.close(descriptor)


def _json(raw: bytes) -> dict:
    def pairs(items):
        value = {}
        for key, child in items:
            if key in value:
                raise ValueError("duplicate JSON key")
            value[key] = child
        return value

    def invalid(value):
        raise ValueError("non JSON number")

    try:
        value = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
        if not isinstance(value, dict):
            raise ValueError("not an object")
        return value
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise _error("invalid_artifact", "封存 JSON 内容无效") from exc


def _names(descriptor: int, allowed: set[str]) -> None:
    found = set()
    with os.scandir(descriptor) as entries:
        for entry in entries:
            if entry.name not in allowed or entry.is_symlink():
                raise _error("unsafe_path", "封存目录含未登记文件、病例或链接")
            found.add(entry.name)
    if found != allowed:
        raise _error("invalid_artifact", "封存目录与固定索引不一致")


@contextmanager
def _reserved_root(reservation: final.FinalReservation):
    _preconditions(reservation)
    root = _real_path(reservation.directory)
    if reservation.marker != root / ".opened":
        raise _error("invalid_reservation", "一次性标记不属于领取目录")
    try:
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise _error("unsafe_path", "封存目录无效") from exc
    try:
        marker_bytes = _read(descriptor, ".opened", 8192)
        marker = _json(marker_bytes)
        expected = {
            "format": "loanreview-final-attempt-v1", "status": "reserved_irreversibly",
            "opened_at": reservation.opened_at, "revision": reservation.revision,
            "freeze_date": final.FREEZE_DATE.isoformat(), "freeze_timezone": str(final.FREEZE_ZONE),
            "required_aliases": ["judge", "main", "reader", "vlm"], "automatic_retry_allowed": False,
        }
        if (set(marker) != {*expected, "reviewer"}
                or any(marker.get(key) != value for key, value in expected.items())
                or type(marker.get("automatic_retry_allowed")) is not bool
                or not isinstance(marker.get("reviewer"), str) or not 1 <= len(marker["reviewer"].strip()) <= 80):
            raise _error("invalid_reservation", "一次性标记内容与领取记录不一致")
        yield descriptor
        if _read(descriptor, ".opened", 8192) != marker_bytes:
            raise _error("artifact_changed", "一次性标记在读取期间发生变化")
    finally:
        os.close(descriptor)


def _manifest(descriptor: int, reservation: final.FinalReservation,
              pinned: FinalManifest | None = None) -> FinalManifest:
    raw = _read(descriptor, "final_manifest.json", MAX_JSON_BYTES)
    digest = hashlib.sha256(raw).hexdigest()
    if pinned is not None and (pinned.revision != reservation.revision or digest != pinned.sha256):
        raise _error("artifact_changed", "封存索引与本次冻结摘要不一致")
    try:
        decoded = _json(raw)
        if decoded.get("synthetic") is not True:
            raise ValueError("synthetic marker must be explicit true")
        value = _PackageManifest.model_validate(decoded)
    except ValueError as exc:
        raise _error("invalid_artifact", "封存索引结构无效") from exc
    if value.revision != reservation.revision:
        raise _error("invalid_reservation", "封存数据与领取记录的冻结版本不一致")
    ids = [case.case_id for case in value.cases]
    if len(ids) != len(set(ids)) or any(not _CASE.fullmatch(cid) for cid in ids):
        raise _error("invalid_artifact", "封存病例编号重复或不安全")
    for case in value.cases:
        pdfs = []
        if not case.files.keys() >= REQUIRED:
            raise _error("invalid_artifact", "索引缺少必要评测产物")
        for name, checksum in case.files.items():
            parts = _relative(name)
            if (len(parts) == 2 and parts[0] == "docs"
                    and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.pdf", parts[1])):
                pdfs.append(name)
            elif name not in REQUIRED | OPTIONAL:
                raise _error("invalid_artifact", "索引包含不允许的文件")
            if not _SHA.fullmatch(checksum):
                raise _error("invalid_artifact", "索引文件摘要无效")
        if not 1 <= len(pdfs) <= MAX_FILES:
            raise _error("artifact_limit", "每笔材料必须包含 1 至 60 份 PDF")
    _names(descriptor, {".opened", "final_manifest.json", *ids})
    return FinalManifest(value.revision, digest, tuple(value.cases))


def load_final_manifest(reservation: final.FinalReservation) -> FinalManifest:
    """Read the fixed index only after reservation; pin its digest for all calls."""
    with _reserved_root(reservation) as descriptor:
        return _manifest(descriptor, reservation)


def _validate_case(case_id: str, blobs: dict[str, bytes]) -> dict[str, Any]:
    raw = {name: _json(content) for name, content in blobs.items() if name.endswith(".json")}
    truth = raw["ground_truth.json"]
    if truth.get("synthetic") is not True or truth.get("schema_version") != "synthetic-ground-truth-v2":
        raise _error("invalid_artifact", "最终答案缺少显式合成数据标识")
    try:
        answer = FinalGroundTruth.model_validate(truth)
        facts = CaseFacts.model_validate(raw["facts_truth.json"])
    except ValueError as exc:
        raise _error("invalid_artifact", "最终答案或事实结构无效") from exc
    manifest = raw["manifest.json"]
    if (answer.case_id != case_id or facts.case_id != case_id
            or manifest.get("case_id") != case_id or manifest.get("synthetic") is not True
            or manifest.get("schema") != "synthetic-manifest-v2"
            or manifest.get("review_date") != answer.review_date.isoformat()
            or facts.review_date != answer.review_date
            or {item.check_id for item in answer.expected_findings} != _CHECKS):
        raise _error("invalid_artifact", "病例、日期、合成标记或检查项不一致")
    files = manifest.get("files")
    if not isinstance(files, list) or not files or any(not isinstance(item, dict) for item in files):
        raise _error("invalid_artifact", "病例材料清单无效")
    registered = {}
    for item in files:
        name = item.get("file")
        if not isinstance(name, str) or len(_relative(name)) != 1 or name in registered:
            raise _error("invalid_artifact", "病例材料名重复或越界")
        path = "docs/" + name
        if path not in blobs or hashlib.sha256(blobs[path]).hexdigest() != item.get("sha256"):
            raise _error("artifact_changed", "病例 manifest 的文件摘要与材料不一致")
        if not blobs[path].startswith(b"%PDF-"):
            raise _error("invalid_artifact", "索引材料不是 PDF 字节流")
        pages = item.get("pages")
        scans = item.get("scanned_pages", [])
        if (type(pages) is not int or not 1 <= pages <= 300 or not isinstance(scans, list)
                or any(type(page) is not int or not 1 <= page <= pages for page in scans)
                or len(scans) != len(set(scans))):
            raise _error("invalid_artifact", "病例页数或扫描页索引无效")
        registered[name] = item
    if set(registered) != {name.removeprefix("docs/") for name in blobs if name.startswith("docs/")}:
        raise _error("invalid_artifact", "病例材料清单与封存索引不一致")
    for doc in facts.documents:
        item = registered.get(doc.file_name)
        if (item is None or doc.case_id != case_id or doc.sha256 != item["sha256"]
                or doc.pages != item["pages"]):
            raise _error("invalid_artifact", "标注事实的文件身份与材料不一致")
    context = raw.get("evaluation_context.json")
    if context is not None:
        allowed = {"synthetic", "schema", "invoice_registry", "entrusted_payment_threshold", "allow_invoice_deferral"}
        if (context.get("synthetic") is not True or set(context) - allowed
                or context.get("schema", "synthetic-evaluation-context-v1") != "synthetic-evaluation-context-v1"
                or not isinstance(context.get("invoice_registry", []), list)
                or type(context.get("allow_invoice_deferral", False)) is not bool):
            raise _error("invalid_artifact", "宿主评测上下文标识或结构无效")
        try:
            for entry in context.get("invoice_registry", []):
                InvoiceRegistryEntry.model_validate(entry)
            threshold = context.get("entrusted_payment_threshold")
            if threshold is not None:
                from decimal import Decimal
                amount = Decimal(str(threshold))
                if not amount.is_finite() or amount < 0:
                    raise ValueError("invalid threshold")
        except (ValueError, ArithmeticError) as exc:
            raise _error("invalid_artifact", "宿主历史登记或阈值无效") from exc
    return {"truth": answer.model_dump(mode="json"), "facts": facts.model_dump(mode="json"),
            "manifest": manifest, "render_log": raw["render_log.json"], "evaluation_context": context}


def _load_case(reservation: final.FinalReservation, case_id: str,
               manifest: FinalManifest | None) -> tuple[dict, dict[str, bytes], FinalManifest]:
    with _reserved_root(reservation) as descriptor:
        pinned = _manifest(descriptor, reservation, manifest)
        entry = next((case for case in pinned.cases if case.case_id == case_id), None)
        if entry is None:
            raise _error("unknown_case", "病例不在本次固定封存清单中")
        with _directory(descriptor, case_id) as case_fd:
            _names(case_fd, {"docs", *(name for name in entry.files if "/" not in name)})
            with _directory(case_fd, "docs") as docs_fd:
                _names(docs_fd, {name[5:] for name in entry.files if name.startswith("docs/")})
            blobs, total = {}, 0
            for name, checksum in entry.files.items():
                limit = MAX_PDF_BYTES if name.startswith("docs/") else MAX_JSON_BYTES
                content = _read(case_fd, name, min(limit, MAX_CASE_BYTES - total))
                total += len(content)
                if hashlib.sha256(content).hexdigest() != checksum:
                    raise _error("artifact_changed", "封存文件与冻结索引摘要不一致")
                blobs[name] = content
        # Recheck the index after all file reads, including an in-place rewrite.
        _manifest(descriptor, reservation, pinned)
    artifacts = _validate_case(case_id, blobs)
    artifacts["source_hashes"] = dict(entry.files)
    return artifacts, blobs, pinned


def load_final_case(reservation: final.FinalReservation, case_id: str,
                    *, manifest: FinalManifest | None = None) -> dict[str, Any]:
    """Host-only answers; never pass this return value as an agent prompt/tool input."""
    return _load_case(reservation, case_id, manifest)[0]


def _create_directories(path: Path) -> int:
    descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[1:]:
            with suppress(FileExistsError):
                os.mkdir(part, 0o700, dir_fd=descriptor)
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except OSError as exc:
        os.close(descriptor)
        raise _error("unsafe_path", "运行视图目录含链接或不是目录") from exc


def _write(parent_fd: int, name: str, content: bytes) -> None:
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent_fd)
    with os.fdopen(descriptor, "wb") as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())


def prepare_review_inputs(reservation: final.FinalReservation, case_id: str, out_dir: Path,
                          *, manifest: FinalManifest | None = None) -> ReviewInputView:
    """Copy verified material bytes; the runtime sees neither labels nor context.

    The caller owns an isolated output directory and must not grant agents access
    to the sealed source or host reports. A preexisting case view is never reused.
    """
    artifacts, blobs, pinned = _load_case(reservation, case_id, manifest)
    destination = _real_path(out_dir) / "review_inputs"
    if destination.is_relative_to(reservation.directory) or "test" in destination.parts:
        raise _error("unsafe_path", "运行视图必须位于封存目录外的独立目录")
    parent_fd = _create_directories(destination)
    created = False
    try:
        try:
            os.mkdir(case_id, 0o700, dir_fd=parent_fd)
            created = True
        except FileExistsError as exc:
            raise _error("view_exists", "运行视图已存在，禁止覆盖或复用") from exc
        with _directory(parent_fd, case_id) as case_fd:
            os.mkdir("docs", 0o700, dir_fd=case_fd)
            with _directory(case_fd, "docs") as docs_fd:
                for name, content in blobs.items():
                    if name.startswith("docs/"):
                        _write(docs_fd, name[5:], content)
                os.fsync(docs_fd)
            # Metadata is published last. No label/scenario/type/seed/history is
            # placed inside the directory reachable by the production importer.
            neutral = {"case_id": case_id, "review_date": artifacts["manifest"]["review_date"]}
            _write(case_fd, "manifest.json", (json.dumps(neutral, sort_keys=True) + "\n").encode())
            os.fsync(case_fd)
        os.fsync(parent_fd)
    except Exception:
        # Do not erase partially copied materials: an unsuccessful view is never
        # returned, and the existing-directory check prevents accidental reuse.
        if created:
            try:
                with _directory(parent_fd, case_id) as case_fd:
                    _write(case_fd, ".incomplete", b"final evaluation input copy failed\n")
            except OSError:
                pass
        raise
    finally:
        os.close(parent_fd)
    provenance = {"scope": "final-v2", "split": "test", "synthetic": True,
        "source_case_id": case_id, "source_directory": str(reservation.directory),
        "revision": reservation.revision, "opened_at": reservation.opened_at,
        "package_manifest_sha256": pinned.sha256, "source_hashes": artifacts["source_hashes"]}
    return ReviewInputView(case_id, destination / case_id, artifacts["source_hashes"], provenance)
