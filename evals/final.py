"""Guard and explicitly invoke one irreversible, frozen final-evaluation attempt.

Ordinary dev/evolution artifact loaders stay unchanged. This guard never lists or
reads material/answer files, and never deletes a marker after any failure.
The trusted final runner calls reserve_attempt only after frozen-source validation.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from loanreview.config import Settings as ServiceSettings
    from loanreview.harness.settings import Settings as RuntimeSettings

FREEZE_DATE = date(2026, 12, 19)
FREEZE_ZONE = ZoneInfo("Asia/Shanghai")


class FinalGuardError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class FinalReservation:
    directory: Path
    marker: Path
    revision: str
    opened_at: str


def _ready(alias: object) -> bool:
    if alias is None:
        return False
    if any(not str(getattr(alias, key, "")).strip() for key in ("provider", "api_base", "model")):
        return False
    endpoint = urlparse(alias.api_base)  # type: ignore[attr-defined]
    if endpoint.scheme not in {"http", "https"} or not endpoint.hostname or endpoint.username or endpoint.password:
        return False
    key = getattr(alias, "api_key", None)
    # Presence only. Never serialize the alias, key, endpoint URL or environment.
    return key is not None and bool(key.get_secret_value().strip())



def utc_now() -> datetime:
    return datetime.now(UTC)


def validate_preconditions(
    *, confirmed: bool, reviewer: str, revision: str, runtime: RuntimeSettings,
    service: ServiceSettings, now: datetime | None = None,
) -> datetime:
    """Reject an ineligible attempt without touching any corpus or output path."""
    if confirmed is not True:
        raise FinalGuardError("confirmation_required", "必须由人明确确认一次性最终评测")
    if not isinstance(reviewer, str) or not 1 <= len(reviewer.strip()) <= 80:
        raise FinalGuardError("reviewer_required", "必须记录明确审核人")
    if not isinstance(revision, str) or not re.fullmatch(r"(?:git:[0-9a-f]{40}|source-sha256:[0-9a-f]{64})", revision):
        raise FinalGuardError("revision_required", "必须绑定冻结的 git 提交或源码包 SHA256")
    instant = now or utc_now()
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise FinalGuardError("invalid_clock", "冻结检查需要带时区的时间")
    if instant.astimezone(FREEZE_ZONE).date() < FREEZE_DATE:
        raise FinalGuardError("before_freeze", "冻结日期尚未到达")
    if runtime.token_budget <= 0 or not 0 < runtime.case_timeout_s <= 900:
        raise FinalGuardError("invalid_runtime_limits", "运行预算须大于零，逐案时限须为1至900秒")
    aliases = {
        "main": runtime.main, "reader": runtime.reader,
        "judge": service.lr_model_judge, "vlm": service.lr_model_vlm,
    }
    missing = [name for name, alias in aliases.items() if not _ready(alias)]
    if not service.llm_enabled or missing:
        raise FinalGuardError("models_not_configured", "需显式启用模型并完整配置 main/reader/judge/vlm")
    return instant

def reserve_attempt(
    directory: Path,
    *,
    confirmed: bool,
    reviewer: str,
    revision: str,
    runtime: RuntimeSettings,
    service: ServiceSettings,
    now: datetime | None = None,
) -> FinalReservation:
    """Create .opened exclusively after preconditions; even a later failed run consumes it.

    `now` is injectable for isolated guard tests; production callers omit it.
    No privileged reset/retry parameter is exposed.
    """
    instant = validate_preconditions(confirmed=confirmed, reviewer=reviewer, revision=revision,
                                     runtime=runtime, service=service, now=now)
    target = directory.expanduser().absolute()
    if target.is_symlink() or target.resolve() != target or not target.is_dir():
        raise FinalGuardError("invalid_directory", "必须使用已存在的真实封存目录，不创建或跟随链接")
    opened_at = instant.astimezone(UTC).isoformat()
    record = {
        "format": "loanreview-final-attempt-v1", "status": "reserved_irreversibly",
        "opened_at": opened_at, "freeze_date": FREEZE_DATE.isoformat(), "freeze_timezone": str(FREEZE_ZONE),
        "reviewer": reviewer.strip(), "revision": revision,
        "required_aliases": ["judge", "main", "reader", "vlm"], "automatic_retry_allowed": False,
    }
    directory_fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            marker_fd = os.open(
                ".opened", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd
            )
        except FileExistsError as exc:
            raise FinalGuardError("already_opened", "最终评测已领取；重复、并发或失败重试均拒绝") from exc
        # If writing fails, the exclusive marker deliberately remains in place.
        with os.fdopen(marker_fd, "w", encoding="utf-8") as marker:
            json.dump(record, marker, ensure_ascii=False, sort_keys=True)
            marker.write("\n")
            marker.flush()
            os.fsync(marker.fileno())
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    return FinalReservation(target, target / ".opened", revision, opened_at)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--i-know-this-is-final", action="store_true")
    parser.add_argument("--reviewer")
    parser.add_argument("--revision")
    parser.add_argument("--source-package", type=Path)
    parser.add_argument("--sealed-root", type=Path, default=Path("data/test"))
    parser.add_argument("--out-dir", type=Path, default=Path("evals/reports/final"))
    args = parser.parse_args(argv)
    # Reject before importing model configuration or touching any filesystem.
    if not args.execute:
        status, reason = "not_run", "必须显式指定--execute才会尝试一次性最终评测"
    elif utc_now().astimezone(FREEZE_ZONE).date() < FREEZE_DATE:
        status, reason = "before_freeze", "冻结日期尚未到达；未读取材料或消耗评测次数"
    elif not args.i_know_this_is_final or not args.reviewer or not args.revision or args.source_package is None:
        status, reason = "confirmation_required", "需要明确确认、审核人、冻结版本和匹配源码包"
    else:
        from .final_run import execute_cli

        return execute_cli(args)
    print(json.dumps({
        "status": status, "guard_implemented": True, "final_runner_connected": True,
        "marker_created": False, "sealed_data_accessed": False, "reason": reason,
    }, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
