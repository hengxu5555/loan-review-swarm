"""Local 25-tool MCP entry point; no model requests during configuration checks."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from loguru import logger

from loanreview.config import Settings
from loanreview.harness.roles import ROLE_IDS, load_all
from loanreview.schemas.tool_io import TOOL_INPUTS

ROOT = Path(__file__).resolve().parents[3]


def runtime_settings() -> Settings:
    from loanreview.harness.tool_models import effective_service_settings

    original = (
        Settings(_env_file=None, _env_ignore_empty=False)
        if os.environ.get("LR_MCP_EXPLICIT_CONFIG") == "1" else Settings()
    )
    home = (original.lr_home or ROOT / "var/lr").expanduser().resolve()
    roots = original.lr_allowed_roots or ":".join(
        str(ROOT / "data" / split) for split in ("v2/dev", "v2/evolution", "dev", "evolution")
    )
    updates = {
        "lr_home": home,
        "var_dir": home,
        "db_url": f"sqlite:///{home / 'review.db'}",
        "data_dir": ROOT / "data",
        "lr_allowed_roots": roots,
    }
    if os.environ.get("SEMANTIC_THRESHOLD"):
        updates["semantic_pass_threshold"] = os.environ["SEMANTIC_THRESHOLD"]
    return effective_service_settings(Settings(_env_file=None, **{**original.model_dump(), **updates}))


def check_configuration(settings: Settings) -> dict:
    """RT-R1.1: values/credentials are never included in the result."""
    home = settings.lr_home or settings.var_dir
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=home):
        writable = True
    roots = [Path(path).expanduser().resolve() for path in settings.lr_allowed_roots.split(":") if path.strip()]
    cards = load_all()
    descriptions = json.loads(Path(__file__).with_name("tool_descriptions.json").read_text())
    contracts = len(TOOL_INPUTS) == 25 and set(TOOL_INPUTS) == set(descriptions)
    roles = len(cards) == 6 and all(set(card.tools) <= TOOL_INPUTS.keys() for card in cards.values())
    judge = bool(settings.llm_api_base and settings.llm_model_main and settings.llm_api_key.get_secret_value())
    checks = {
        "state_directory_writable": writable,
        "allowed_roots_exist": bool(roots) and all(p.is_dir() for p in roots),
        "tool_contracts_25": contracts,
        "role_cards_6": roles,
    }
    return {
        "ok": all(checks.values()),
        "checks": checks,
        "models": {
            "judge_configured": judge,
            "model_requests_enabled": settings.llm_enabled,
            "status": "尚未进行真实模型联调",
        },
        "scope": "本地25工具与六角色契约检查，不调用模型",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="lr：六角色、25工具的本地MCP服务")
    parser.add_argument("--check", action="store_true", help="检查配置，不启动服务、不调用模型")
    parser.add_argument("--transport", choices=("http", "stdio"), default="http")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--case-path", type=Path, help="stdio进程的唯一材料包")
    parser.add_argument("--review-date", help="材料缺少manifest/case审核日期时显式指定")
    parser.add_argument("--role", choices=ROLE_IDS, help="stdio进程固定角色；不能由模型自报改变")
    args = parser.parse_args()
    settings = runtime_settings()
    if args.check:
        result = check_configuration(settings)
        logger.info("配置检查：{}", json.dumps(result, ensure_ascii=False))
        return 0 if result["ok"] else 1
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("本地实现只监听回环地址")
    from loanreview.store.repository import Repository

    repo = Repository(settings)
    if args.transport == "http":
        import uvicorn

        from loanreview.mcp_server.app import build_http_app

        uvicorn.run(build_http_app(repo), host=args.host, port=args.port, log_level="warning")
    else:
        if args.case_path is None or args.role is None:
            parser.error("stdio须显式指定--case-path与--role；身份不能由调用参数决定")
        from loanreview.mcp_server.agent_guards import AgentPrincipal
        from loanreview.mcp_server.agent_server import build_server
        from loanreview.store.agent_store import begin_agent_run, open_agent_case

        case_id = open_agent_case(repo, args.case_path, args.review_date)
        run = begin_agent_run(repo, case_id)
        server = build_server(repo, role=args.role, principal=AgentPrincipal(args.role, case_id, run.run_id))
        # Generic stdio has no authenticated human approval side channel. ASK calls
        # therefore fail closed until a supported host broker provides confirmation.
        server.run(transport="stdio", show_banner=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
