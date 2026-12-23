"""Trusted local host: prepare one run, connect many fixed-role stdio clients.

Grants are private host files, never tool arguments. No model configuration or
human-confirmation issuer is exposed. This entry deliberately disables tool LLMs.
"""

import argparse
import json
import os
import stat
from pathlib import Path


def private_json(path: Path, payload: dict) -> None:
    with open(path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def prepare_session(repo, case_path, review_date: str, session_dir: Path) -> dict:
    from loanreview.store.agent_store import (
        begin_agent_run,
        finish_agent_run,
        issue_agent_tokens,
        open_agent_case,
        revoke_agent_tokens,
    )

    session_dir = Path(session_dir).absolute()
    if session_dir.exists() or any(p.is_symlink() for p in (session_dir, *session_dir.parents)):
        raise ValueError("Session directory must be new and must not cross symlinks")
    if not str(repo.engine.url).startswith("sqlite:///"):
        raise ValueError("This local adapter supports only an explicit local SQLite database")
    session_dir.mkdir(parents=True, mode=0o700)
    (session_dir / "grants").mkdir(mode=0o700)
    case_id = open_agent_case(repo, case_path, review_date)
    run = begin_agent_run(repo, case_id)
    tokens = issue_agent_tokens(repo, run.run_id)
    try:
        for role, token in tokens.items():
            private_json(
                session_dir / "grants" / (role + ".json"),
                {
                    "schema": "lr-local-role-grant-v1",
                    "role": role,
                    "case_id": case_id,
                    "run_id": run.run_id,
                    "token": token,
                    "db_url": str(repo.engine.url),
                    "var_dir": str(repo.settings.var_dir.resolve()),
                    "allowed_roots": repo.settings.lr_allowed_roots,
                },
            )
        manifest = {
            "schema": "lr-local-shared-session-v1",
            "case_id": case_id,
            "run_id": run.run_id,
            "roles": sorted(tokens),
            "grant_directory": "grants",
            "tool_models_enabled": False,
            "confirmation_bridge": "unavailable_fail_closed",
        }
        private_json(session_dir / "session.json", manifest)
        return manifest
    except BaseException:
        # No half-written host session retains live capabilities.
        revoke_agent_tokens(repo, run.run_id)
        finish_agent_run(repo, run.run_id, error="Shared host session preparation failed")
        raise


def read_grant(path: Path) -> dict:
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Grant file must not cross symlinks")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 16384 or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError("Grant file must be a bounded owner-only regular file")
    payload = json.loads(path.read_text(encoding="utf-8"))
    keys = {"schema", "role", "case_id", "run_id", "token", "db_url", "var_dir", "allowed_roots"}
    if (
        not isinstance(payload, dict)
        or set(payload) != keys
        or payload["schema"] != "lr-local-role-grant-v1"
        or any(not isinstance(value, str) or not value for value in payload.values())
        or not payload["db_url"].startswith("sqlite:///")
        or not Path(payload["var_dir"]).is_absolute()
    ):
        raise ValueError("Invalid local role grant")
    return payload


def repository(grant: dict):
    from loanreview.config import Settings
    from loanreview.store.repository import Repository

    return Repository(
        Settings(
            _env_file=None,
            db_url=grant["db_url"],
            var_dir=Path(grant["var_dir"]),
            lr_allowed_roots=grant["allowed_roots"],
            llm_enabled=False,
            ocr_backend="none",
            skill_evolution_enabled=False,
        )
    )


def server_for_grant(path: Path, *, role: str):
    from fastmcp import FastMCP

    import loanreview.mcp_server.agent_server as server_module
    from loanreview.mcp_server.agent_guards import role_tools
    from loanreview.mcp_server.agent_server import DispatchTool
    from loanreview.mcp_server.agent_service import AgentReviewService
    from loanreview.mcp_server.envelope import error
    from loanreview.schemas.tool_io import TOOL_INPUTS
    from loanreview.store.agent_store import resolve_agent_token

    grant = read_grant(path)
    if grant["role"] != role:
        raise ValueError("The fixed connector role differs from its host grant")
    repo = repository(grant)

    def principal():
        identity = resolve_agent_token(repo, grant["token"])
        if identity is None or (identity.actor, identity.case_id, identity.run_id) != (
            role,
            grant["case_id"],
            grant["run_id"],
        ):
            return None
        return identity

    if principal() is None:
        raise ValueError("Host grant is expired, revoked, or does not match its run")
    service = AgentReviewService(repo)
    descriptions = json.loads(Path(server_module.__file__).with_name("tool_descriptions.json").read_text())
    server = FastMCP("lr")

    def operation(name):
        def dispatch(args):
            identity = principal()
            if identity is None:
                return error("E_ACTOR", "角色凭据已失效", "由可信宿主重新分配有效运行；不要重试旧凭据。")
            return service.dispatch(name, args, principal=identity, confirmation_nonce=None, raw_args=args)

        return dispatch

    for name in sorted(role_tools(role)):
        server.add_tool(
            DispatchTool(
                name=name,
                description=descriptions[name],
                parameters=TOOL_INPUTS[name].model_json_schema(),
                operation=operation(name),
            )
        )
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("prepare", help="Host-only preparation; creates one run and six private grants")
    init.add_argument("--case-path", type=Path, required=True)
    init.add_argument("--review-date", required=True)
    init.add_argument("--state-dir", type=Path, required=True)
    serve = sub.add_parser("serve", help="Connect to an existing run; never opens a new case/run")
    serve.add_argument("--grant-file", type=Path, required=True)
    serve.add_argument("--role", required=True)
    revoke = sub.add_parser("revoke", help="Host-only revocation of one prepared session")
    revoke.add_argument("--grant-file", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        state = args.state_dir.absolute()
        if state.exists() or any(p.is_symlink() for p in (state, *state.parents)):
            raise ValueError("State directory must be new and must not cross symlinks")
        state.mkdir(parents=True, mode=0o700)
        # Import project config outside the project cwd; no dotenv is supplied.
        source = args.case_path.resolve()
        os.chdir(state)
        from loanreview.config import Settings
        from loanreview.store.repository import Repository

        repo = Repository(
            Settings(
                _env_file=None,
                db_url=f"sqlite:///{state / 'review.db'}",
                var_dir=state / "var",
                lr_allowed_roots=str(source),
                llm_enabled=False,
                ocr_backend="none",
            )
        )
        result = prepare_session(repo, source, args.review_date, state / "session")
        print(json.dumps(result, ensure_ascii=False))
    else:
        grant_path = args.grant_file.absolute()
        grant = read_grant(grant_path)
        os.chdir(grant_path.parent)
        if args.command == "serve":
            server_for_grant(grant_path, role=args.role).run(transport="stdio", show_banner=False)
        else:
            from loanreview.store.agent_store import revoke_agent_tokens

            revoke_agent_tokens(repository(grant), grant["run_id"])
            print(json.dumps({"revoked": True, "run_id": grant["run_id"]}))


if __name__ == "__main__":
    main()
