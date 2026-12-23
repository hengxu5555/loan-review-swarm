"""Narrow, host-initiated reuse of an unapproved failed synthetic dev Flow."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from sqlmodel import Session, select

from loanreview.store.agent_models import AgentCaseRow, AgentGrantRow, ToolConfirmationRow
from loanreview.store.models import CaseRow, DecisionRow, PolicyRow, RunRow, SkillExperienceRow

from .contracts import StartRun
from .errors import error
from .materials import ALLOWED

if TYPE_CHECKING:
    from .manager import Manager, Run


def material_hashes(folder: Path) -> dict[str, str]:
    docs = folder / "docs"
    if folder.is_symlink() or docs.is_symlink() or not docs.is_dir():
        raise ValueError("材料目录不可复用")
    files = sorted(docs.iterdir())
    if not 1 <= len(files) <= 60:
        raise ValueError("材料数量已变化")
    result = {}
    total = 0
    for path in files:
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in ALLOWED:
            raise ValueError("材料类型已变化")
        size = path.stat().st_size
        total += size
        if size > 40 * 1024**2 or total > 100 * 1024**2:
            raise ValueError("材料大小已变化")
        result[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def validate_resume(manager: Manager, run: Run) -> str:
    """Recheck at queue admission and execution, without copying/resetting facts."""
    request = StartRun.model_validate(run.request)
    if (
        not manager.runtime or not manager.runtime.flow_segment_documents
        or run.summary.get("mode") != "flow" or request.mode != "flow"
        or not request.sample_id or not request.sample_id.startswith("dev-")
        or request.upload_id or request.inherit_run_id
        or run.summary.get("source_label") != request.sample_id
        or run.summary.get("execution") != ("test_injected" if manager.executor else "real_sdk")
    ):
        raise error(409, "RESUME_NOT_AVAILABLE", "仅显式启用分段录入的原始开发样例 Flow 可续跑")
    repo = manager.repository(run)
    cid, rid = run.summary.get("case_id"), run.summary.get("sdk_run_id")
    with Session(repo.engine) as session:
        case = session.get(CaseRow, cid) if cid else None
        binding = session.get(AgentCaseRow, cid) if cid else None
        attempt = session.get(RunRow, rid) if rid else None
        if (case is None or binding is None or attempt is None or binding.run_id != rid
                or attempt.case_id != cid or attempt.mode != "agents" or attempt.status != "failed"
                or not attempt.ended_at or case.status not in {"failed", "extracted", "reviewing"}
                or case.report_json is not None or case.review_date != request.review_date.isoformat()):
            raise error(409, "RESUME_STATE", "续跑要求上次 SDK 已失败停止，且尚无草稿或定稿")
        if (
            session.exec(select(AgentGrantRow).where(AgentGrantRow.case_id == cid,
                                                   AgentGrantRow.revoked == False)).first()  # noqa: E712
            or session.exec(select(DecisionRow).where(DecisionRow.case_id == cid)).first()
            or session.exec(select(ToolConfirmationRow).where(ToolConfirmationRow.case_id == cid)).first()
            or session.exec(select(PolicyRow)).first()
            or session.exec(select(SkillExperienceRow)).first()
        ):
            raise error(409, "RESUME_APPROVAL_STATE", "存在未回收凭据或裁决、确认、审批资产，不能续跑")
        registered, fingerprint = Path(case.source_dir), binding.fingerprint
    try:
        original = manager.source(run.owner, request)
        local = run.home / "materials"
        if not registered.resolve().is_relative_to((repo.settings.var_dir / "agent_cases").resolve()):
            raise ValueError("登记材料不属于本次隔离运行")
        hashes = material_hashes(original)
        if hashes != material_hashes(local) or hashes != material_hashes(registered):
            raise ValueError("材料不一致")
        actual = hashlib.sha256(json.dumps(sorted(set(hashes.values()))).encode()).hexdigest()
        metadata = local / "case.json"
        if (actual != fingerprint or metadata.is_symlink() or metadata.stat().st_size > 65536
                or json.loads(metadata.read_text()) != {"review_date": request.review_date.isoformat()}):
            raise ValueError("已登记材料或基准日已变化")
    except (OSError, ValueError, KeyError):
        raise error(409, "RESUME_MATERIAL_CHANGED", "原始开发样例、隔离材料或登记指纹已变化，请重新立案") from None
    return fingerprint
