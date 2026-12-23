"""Loopback-only demonstration API with typed OpenAPI responses."""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from loguru import logger
from pydantic import ValidationError
from sse_starlette.sse import EventSourceResponse
from starlette.datastructures import UploadFile
from starlette.middleware.trustedhost import TrustedHostMiddleware

from loanreview.api.contracts import (
    Capabilities,
    CaseDetail,
    CaseList,
    CheckList,
    DecisionRequest,
    DecisionResponse,
    DryRunList,
    EvalList,
    EvalReport,
    FindingList,
    HealthResponse,
    PolicyDryRunItem,
    PolicyList,
    ReviewerRequest,
    ReviewRequest,
    RunResponse,
    Sample,
    SampleList,
    SampleRequest,
    Skill,
    SkillDecisionSourceList,
    SkillDetail,
    SkillExperienceDraftRequest,
    SkillExperienceList,
    SkillExperienceReviewRequest,
    SkillList,
)
from loanreview.config import Settings, settings
from loanreview.ingest.loader import load_case_bundle
from loanreview.ingest_zip import MAX_ARCHIVE, unpack_materials
from loanreview.llm.structured import StructuredClient, configured
from loanreview.mcp_server.server import create_server
from loanreview.parsing.ocr import OCRUnavailable, TesseractOCR
from loanreview.parsing.render import render_page
from loanreview.pipeline.orchestrator import execute_run
from loanreview.schemas import Document, Policy, ReviewReport, SkillExperience, SkillExperienceSnapshot
from loanreview.schemas.skill_experience import SkillExperienceStatus, SkillId
from loanreview.store.repository import Conflict, Repository

ALLOWED_ORIGINS = {
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
}


def create_app(config: Settings | None = None) -> FastAPI:
    config = config or settings
    repo = Repository(config)
    mcp_app = create_server(repo, dynamic=True).http_app(path="/")

    def load_options(*, synthetic: bool = False) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if configured(config):
            options["llm_client"] = StructuredClient(config)
        if config.ocr_backend == "tesseract":
            options["ocr_adapter"] = TesseractOCR(
                language=config.ocr_language,
                tessdata_dir=str(config.ocr_tessdata_dir) if config.ocr_tessdata_dir else None,
            )
        if synthetic and config.demo_seal_detection:
            from loanreview.extraction.seals import synthetic_demo_seal_config

            options["seal_config"] = synthetic_demo_seal_config()
        return options

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        repo.recover_interrupted_runs()
        async with mcp_app.lifespan(mcp_app):
            yield
        from loanreview.swarm.runner import close_case

        for case in repo.list_cases():
            await close_case(case.case_id)

    app = FastAPI(title="放款审核工作台 · 本地演示", version="0.2.0", lifespan=lifespan)
    app.state.repository = repo
    app.mount("/mcp", mcp_app)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    @app.middleware("http")
    async def local_origin(request: Request, call_next: Any):
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse(status_code=403, content={"detail": "本地演示不接受跨站请求"})
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(KeyError)
    async def not_found(request: Request, exc: KeyError):
        return JSONResponse(status_code=404, content={"detail": str(exc).strip("'")})

    @app.exception_handler(Conflict)
    async def conflict(request: Request, exc: Conflict):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def invalid(request: Request, exc: ValueError):
        detail = "请求数据校验失败" if isinstance(exc, ValidationError) else str(exc)
        return JSONResponse(status_code=422, content={"detail": detail})

    @app.get("/api/health", response_model=HealthResponse)
    def health():
        from loanreview.swarm.runner import is_available

        ocr_ready = False
        if config.ocr_backend == "tesseract":
            with suppress(OCRUnavailable):
                ocr_ready = (
                    set(config.ocr_language.split("+"))
                    <= TesseractOCR(
                        language=config.ocr_language,
                        tessdata_dir=str(config.ocr_tessdata_dir) if config.ocr_tessdata_dir else None,
                    ).available_languages()
                )
        return HealthResponse(
            capabilities=Capabilities(swarm=is_available(config), llm=configured(config), ocr=ocr_ready),
            capability_notes={
                "swarm": "已配置运行入口，需真实模型联调验证" if is_available(config) else "未启用或模型配置不完整",
                "llm": "已配置结构化接口，未代表服务已实测" if configured(config) else "未启用模型，语义差异转人工",
                "ocr": "本地Tesseract及指定语言可用" if ocr_ready else "未启用OCR或缺少指定语言字库",
                "seals": "已启用合成样例区域可见性检测；上传材料仍需人工指定区域"
                if config.demo_seal_detection
                else "未启用图像区域检测，签章待人工",
                "evolution": "口径审批与后案复用可本地验证；SDK方法库自动演进尚未实测",
            },
        )

    @app.get("/api/checks", response_model=CheckList)
    def checks():
        from loanreview import semantic
        from loanreview.rules import registry

        _ = semantic
        items = list(registry.all_specs().values())
        return CheckList(items=items, count=len(items))

    @app.get("/api/cases", response_model=CaseList)
    def cases():
        items = repo.list_cases()
        return CaseList(items=items, count=len(items))

    @app.get("/api/samples", response_model=SampleList)
    def samples():
        items = []
        labels = {
            "dev-001": "基础材料",
            "dev-002": "基础材料（二）",
            "dev-003": "基础材料（三）",
            "dev-004": "基础材料（四）",
            "dev-016": "收款人不一致",
            "dev-013": "签署合同缺少借款人章",
            "dev-015": "发票金额不足",
            "dev-020": "日期逻辑异常",
        }
        for split in ("dev", "evolution"):
            root = config.data_dir / split
            if root.exists():
                for path in sorted(root.iterdir()):
                    if path.is_dir() and (path / "docs").is_dir():
                        items.append(
                            Sample(
                                id=path.name,
                                label=labels.get(path.name, path.name),
                                description="合成数字材料 · 仅供本地测试",
                            )
                        )
        return SampleList(items=items, count=len(items))

    @app.post("/api/cases", response_model=CaseDetail, status_code=201)
    async def import_case(request: Request):
        if "application/json" in request.headers.get("content-type", ""):
            body = SampleRequest.model_validate(await request.json())
            if body.sample in {c.case_id for c in repo.list_cases()}:
                return repo.detail(body.sample)
            split = "evolution" if body.sample.startswith("evolution") else "dev"
            source = (config.data_dir / split / body.sample).resolve()
            if not source.is_dir():
                raise KeyError("样例不存在，请先运行 make datagen")
            # Snapshot only source materials and public context; never copy evaluation answers.
            target = (config.var_dir / "cases" / body.sample).resolve()
            target.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source / "docs", target / "docs", dirs_exist_ok=True)
            if (source / "case.json").is_file():
                shutil.copy2(source / "case.json", target / "case.json")
            bundle = await asyncio.to_thread(load_case_bundle, target, body.sample, **load_options(synthetic=True))
            await asyncio.to_thread(repo.import_case, bundle, target)
            return repo.detail(body.sample)
        # Client-side metadata is not authoritative for threshold or invoice registry.
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > MAX_ARCHIVE + 1024 * 1024:
            raise HTTPException(413, "上传包超过40 MB")
        async with request.form(max_files=1, max_fields=3, max_part_size=MAX_ARCHIVE) as form:
            upload = form.get("file")
            if not isinstance(upload, UploadFile) or not (upload.filename or "").lower().endswith(".zip"):
                raise ValueError("请上传ZIP材料包")
            review_date = date.fromisoformat(str(form.get("review_date", "")))
            case_id = "case-" + uuid.uuid4().hex[:12]
            target = (config.var_dir / "cases" / case_id).resolve()
            try:
                with tempfile.TemporaryDirectory() as temporary:
                    archive = Path(temporary) / "materials.zip"
                    size = 0
                    with archive.open("wb") as stream:
                        while chunk := await upload.read(1024 * 1024):
                            size += len(chunk)
                            if size > MAX_ARCHIVE:
                                raise HTTPException(413, "上传包超过40 MB")
                            stream.write(chunk)
                    await asyncio.to_thread(unpack_materials, archive, target)
                bundle = await asyncio.to_thread(load_case_bundle, target, case_id, review_date, **load_options())
                await asyncio.to_thread(repo.import_case, bundle, target)
            except Exception:
                shutil.rmtree(target, ignore_errors=True)
                raise
            return repo.detail(case_id)

    @app.get("/api/cases/{case_id}", response_model=CaseDetail)
    def case_detail(case_id: str):
        return repo.detail(case_id)

    @app.post("/api/cases/{case_id}/review", response_model=RunResponse, status_code=202)
    def review(case_id: str, body: ReviewRequest, tasks: BackgroundTasks):
        run = repo.begin_run(case_id, body.mode)
        if run.mode == "swarm":
            from loanreview.swarm.runner import execute_swarm

            tasks.add_task(execute_swarm, repo, run)
        else:
            tasks.add_task(execute_run, repo, run)
        return RunResponse(run_id=run.run_id, case_id=case_id, mode=run.mode, status="running")

    @app.get("/api/cases/{case_id}/findings", response_model=FindingList)
    def findings(case_id: str, current: bool = True):
        items = repo.findings(case_id, current)
        return FindingList(items=items, count=len(items))

    @app.get("/api/cases/{case_id}/report", response_model=ReviewReport)
    def report(case_id: str):
        return repo.report(case_id)

    @app.get("/api/cases/{case_id}/documents/{doc_id}/file")
    def document(case_id: str, doc_id: str):
        row = repo.document(case_id, doc_id)
        return FileResponse(row.path)

    @app.get("/api/cases/{case_id}/documents/{doc_id}/pages/{page}.png")
    def page_image(case_id: str, doc_id: str, page: int):
        row = repo.document(case_id, doc_id)
        doc = Document.model_validate_json(row.payload)
        if not 1 <= page <= doc.pages:
            raise KeyError("页码超出范围")
        path = Path(row.path)
        if path.suffix.lower() != ".pdf":
            return FileResponse(path)
        return FileResponse(render_page(path, page, config.var_dir / "pages"), media_type="image/png")

    @app.get("/api/cases/{case_id}/events")
    async def events(case_id: str, request: Request, after: int = 0):
        repo.detail(case_id)
        cursor = max(after, int(request.headers.get("last-event-id", "0")))

        async def stream():
            nonlocal cursor
            while not await request.is_disconnected():
                for event in await asyncio.to_thread(repo.events, case_id, cursor):
                    cursor = event.id
                    yield {"id": str(event.id), "data": event.model_dump_json()}
                await asyncio.sleep(0.5)

        return EventSourceResponse(stream(), ping=15)

    @app.post("/api/findings/{finding_id}/decisions", response_model=DecisionResponse)
    def decision(finding_id: str, body: DecisionRequest):
        return repo.decide(finding_id, body)

    @app.post("/api/cases/{case_id}/adjudication-complete", response_model=CaseDetail)
    async def complete(case_id: str):
        repo.adjudication_complete(case_id)
        from loanreview.swarm.runner import resume_case

        await resume_case(repo, case_id, "本案人工裁决已全部完成。")
        return repo.detail(case_id)

    @app.post("/api/cases/{case_id}/finalize", response_model=CaseDetail)
    async def finalize(case_id: str):
        repo.finalize(case_id)
        from loanreview.swarm.runner import close_case

        await close_case(case_id)
        return repo.detail(case_id)

    @app.get("/api/policies", response_model=PolicyList)
    def policies():
        items = repo.policies()
        return PolicyList(items=items, count=len(items))

    @app.post("/api/policies", response_model=Policy)
    def save_policy(body: Policy):
        return repo.save_policy(body)

    @app.post("/api/policies/{policy_id}/activate", response_model=Policy)
    def activate_policy(policy_id: str, body: ReviewerRequest):
        return repo.set_policy_status(policy_id, "ACTIVE", body.reviewer, body.expected_version)

    @app.post("/api/policies/{policy_id}/retire", response_model=Policy)
    def retire_policy(policy_id: str, body: ReviewerRequest):
        return repo.set_policy_status(policy_id, "RETIRED", body.reviewer, body.expected_version)

    @app.post("/api/policies/{policy_id}/dry-run", response_model=DryRunList)
    def policy_dry_run(policy_id: str):
        from loanreview.policy.store import validate_activation
        from loanreview.review.engine import evaluate_facts
        from loanreview.rules import registry

        choices = [p for p in repo.policies() if p.policy_id == policy_id]
        if not choices:
            raise KeyError("口径不存在")
        policy = choices[-1]
        validate_activation(policy, registry.all_specs()[policy.check_id])
        policy = policy.model_copy(update={"status": "ACTIVE", "approved_by": "dry-run"})
        items = []
        active = repo.policies(active_only=True)
        candidate = [p for p in active if p.policy_id != policy.policy_id] + [policy]
        for case in repo.list_cases():
            facts = repo.facts(case.case_id)
            before = {(f.check_id, f.subject_key): f for f in evaluate_facts(facts, active)}
            for outcome in evaluate_facts(facts, candidate):
                finding = before.get((outcome.check_id, outcome.subject_key))
                if finding and outcome.status != finding.status:
                    items.append(PolicyDryRunItem(case_id=case.case_id, before=finding.status, after=outcome.status))
        return DryRunList(items=items, count=len(items))

    @app.get("/api/skills", response_model=SkillList)
    def skills():
        items = []
        root = Path(__file__).resolve().parents[3] / "skills"
        for path in sorted(root.glob("lr-*/SKILL.md")):
            content = path.read_text(encoding="utf-8")
            labels = {
                "lr-chief": ("chief_reviewer", "主审核员"),
                "lr-conditions": ("condition_analyst", "批复条件解析员"),
                "lr-completeness": ("completeness_reviewer", "材料完整性审核员"),
                "lr-contract": ("contract_reviewer", "合同审核员"),
                "lr-payment": ("payment_reviewer", "支付用途审核员"),
            }
            role, label = labels.get(path.parent.name, ("", path.parent.name))
            description = next(
                (line.split(":", 1)[1].strip() for line in content.splitlines() if line.startswith("description:")),
                "角色审核操作规范",
            )
            items.append(
                Skill(
                    name=path.parent.name,
                    role=role,
                    label=label,
                    description=description,
                    status="available",
                    entries=0,
                )
            )
        return SkillList(items=items, count=len(items))

    @app.get("/api/skills/{name}", response_model=SkillDetail)
    def skill_detail(name: str):
        item = next((item for item in skills().items if item.name == name), None)
        if item is None:
            raise KeyError("角色方法不存在")
        root = Path(__file__).resolve().parents[3] / "skills" / item.name
        files = [str(p.relative_to(root)) for p in sorted(root.rglob("*.md")) if p.is_file() and not p.is_symlink()]
        return SkillDetail(
            name=name, role=item.role, content=(root / "SKILL.md").read_text(encoding="utf-8"), files=files
        )

    @app.get("/api/skill-experiences", response_model=SkillExperienceList)
    def skill_experiences(skill_id: SkillId | None = None, status: SkillExperienceStatus | None = None):
        items = [item for item in repo.skill_experiences(skill_id) if status is None or item.status == status]
        return SkillExperienceList(items=items, count=len(items))

    @app.get("/api/skill-experiences/decision-sources", response_model=SkillDecisionSourceList)
    def skill_decision_sources():
        items = repo.skill_decision_sources()
        return SkillDecisionSourceList.model_validate({"items": items, "count": len(items)})

    @app.post("/api/skill-experiences/from-decision", response_model=SkillExperience, status_code=201)
    def propose_skill_from_decision(body: SkillExperienceDraftRequest):
        return repo.propose_skill_from_decision(body.decision_id, body.skill_id, body.change)

    @app.get("/api/skill-experiences/{experience_id}", response_model=SkillExperience)
    def skill_experience(experience_id: str):
        return repo.skill_experience(experience_id)

    @app.get("/api/skill-experiences/{experience_id}/history", response_model=SkillExperienceList)
    def skill_experience_history(experience_id: str):
        items = repo.skill_experience_history(experience_id)
        return SkillExperienceList(items=items, count=len(items))

    @app.post("/api/skill-experiences/{experience_id}/{action}", response_model=SkillExperience)
    def review_skill_experience(
        experience_id: str,
        action: Literal["approve", "reject", "retire", "activate"],
        body: SkillExperienceReviewRequest,
    ):
        return repo.review_skill_experience(experience_id, action, body.reviewer, body.reason, body.expected_version)

    @app.get("/api/runs/{run_id}/skill-experiences", response_model=SkillExperienceSnapshot)
    def skill_experience_snapshot(run_id: str):
        return repo.skill_experience_snapshot(run_id)

    def eval_files() -> list[Path]:
        return sorted(Path("evals/reports").glob("*.json"), reverse=True)

    @app.get("/api/evals/reports", response_model=EvalList)
    def eval_reports():
        items = []
        for path in eval_files():
            try:
                data = json.loads(path.read_text())
                metrics = data.get("metrics", data.get("summary", {}))
                created_at = data.get("created_at", data.get("timestamp", ""))
                if not created_at:
                    created_at = datetime.strptime(path.stem.split("-")[0], "%Y%m%dT%H%M%S%fZ").isoformat() + "Z"
                items.append(
                    EvalReport(
                        id=path.stem,
                        split=data.get("split", "dev"),
                        mode=data.get("mode", "pipeline"),
                        profile=data.get("profile", ""),
                        created_at=created_at,
                        metrics={k: v for k, v in metrics.items() if isinstance(v, (int, float)) or v is None},
                        limitations=data.get("limitations", []),
                        cases=metrics.get("case_count", len(data.get("cases", []))),
                    )
                )
            except (ValueError, TypeError):
                logger.warning("Invalid evaluation report: {}", path.name)
        return EvalList(items=items, count=len(items))

    @app.get("/api/evals/reports/{report_id}")
    def eval_report(report_id: str):
        path = next((p for p in eval_files() if p.stem == report_id), None)
        if path is None:
            raise KeyError("报告不存在")
        return json.loads(path.read_text())

    return app


app = create_app()
