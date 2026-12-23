"""Own one local MCP process; never attach to or stop a pre-existing listener."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing, suppress
from pathlib import Path
from typing import Any, BinaryIO

import httpx
from fastmcp import Client

from loanreview.config import Settings as ServiceSettings
from loanreview.harness.roles import REPO, load_all


class McpProcessError(RuntimeError):
    """Bounded local startup, readiness or discovery failed."""


def _available_port(preferred: int) -> int:
    # The server's CLI binds its own socket. Do not connect to a listener just
    # because it already answers /health on the requested port.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", preferred))
        except OSError:
            listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


class McpProcess:
    def __init__(
        self,
        lr_home: Path,
        *,
        allowed_roots: Sequence[Path],
        log_path: Path | None = None,
        port: int = 8765,
        llm_enabled: bool = False,
        service_settings: ServiceSettings | None = None,
        startup_timeout: float = 20,
        shutdown_timeout: float = 5,
    ) -> None:
        if not 0 <= port <= 65535 or min(startup_timeout, shutdown_timeout) <= 0:
            raise ValueError("端口与启动/停止时限无效")
        self.lr_home = lr_home.expanduser().resolve()
        self.allowed_roots = tuple(path.expanduser().resolve() for path in allowed_roots)
        if not self.allowed_roots or any(not path.is_dir() or os.pathsep in str(path) for path in self.allowed_roots):
            raise ValueError("allowed_roots 必须包含现有目录，路径不能包含根目录分隔符")
        self.log_path = (log_path or self.lr_home.parent / "mcp.log").expanduser().absolute()
        # Keep the invoking environment, including its venv symlink: resolving
        # the link would select the base interpreter and lose installed deps.
        self.python = Path(sys.executable).absolute()
        if not self.python.is_file() or not os.access(self.python, os.X_OK):
            raise McpProcessError("当前 Python 解释器不可执行；请从已安装项目依赖的环境启动")
        self.port = port
        self.llm_enabled = llm_enabled
        if llm_enabled and (service_settings is None or not service_settings.llm_enabled):
            raise ValueError("工具模型启用须显式提供已启用的 service_settings")
        self.service_settings = service_settings.model_copy(deep=True) if service_settings is not None else None
        self.startup_timeout = startup_timeout
        self.shutdown_timeout = shutdown_timeout
        self._process: asyncio.subprocess.Process | None = None
        self._log: BinaryIO | None = None
        self._entered = False

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process is not None else None

    @property
    def returncode(self) -> int | None:
        return self._process.returncode if self._process is not None else None

    @property
    def database(self) -> Path:
        return self.lr_home / "review.db"

    def mcp_url(self, role: str) -> str:
        if role not in load_all():
            raise ValueError("未知角色")
        return f"{self.base_url}/r/{role}/mcp"

    def _environment(self) -> dict[str, str]:
        env = os.environ.copy()
        config = self.service_settings
        if config is not None:
            # Environment aliases must not beat explicit object parameters.
            for key in list(env):
                if key.upper().startswith(("LR_MODEL_JUDGE", "LR_MODEL_VLM")):
                    del env[key]
            for name in (
                "llm_provider", "llm_api_base", "llm_api_key", "llm_model_main", "llm_model_extract",
                "llm_timeout_seconds", "llm_response_format", "llm_cache", "ocr_backend", "ocr_language",
                "semantic_pass_threshold", "swarm_token_budget", "entrusted_payment_threshold",
            ):
                value = getattr(config, name)
                if value is None:
                    env.pop(name.upper(), None)
                    continue
                if hasattr(value, "get_secret_value"):
                    value = value.get_secret_value()
                env[name.upper()] = str(value).lower() if isinstance(value, bool) else str(value)
            env["SEMANTIC_THRESHOLD"] = str(config.semantic_pass_threshold)
            if config.ocr_tessdata_dir is None:
                env.pop("OCR_TESSDATA_DIR", None)
            else:
                env["OCR_TESSDATA_DIR"] = str(config.ocr_tessdata_dir)
            for name in ("lr_model_judge", "lr_model_vlm"):
                alias = getattr(config, name)
                # Explicit null suppresses unrelated aliases from a cwd dotenv too.
                env[name.upper()] = "null" if alias is None else "{}"
                if alias is not None:
                    for field in ("provider", "api_base", "api_key", "model"):
                        value = getattr(alias, field)
                        env[f"{name.upper()}__{field.upper()}"] = (
                            value.get_secret_value() if hasattr(value, "get_secret_value") else str(value)
                        )
        env.update(
            LR_HOME=str(self.lr_home), VAR_DIR=str(self.lr_home), DB_URL=f"sqlite:///{self.database}",
            LR_ALLOWED_ROOTS=os.pathsep.join(map(str, self.allowed_roots)),
            LLM_ENABLED=str(self.llm_enabled).lower(), PYTHONUNBUFFERED="1",
            LR_MCP_EXPLICIT_CONFIG="1" if config is not None else "0",
            PYTHONPATH=os.pathsep.join(filter(None, [str(REPO / "src"), env.get("PYTHONPATH", "")])),
        )
        return env

    async def __aenter__(self) -> McpProcess:
        if self._entered:
            raise McpProcessError("一个管理器只能启动一次；请为新运行创建新实例")
        self._entered = True
        self.lr_home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.port = _available_port(self.port)
        # Preserve secrets for an explicitly enabled judge, without logging the
        # environment. Local tests/default launches forcibly disable model calls.
        env = self._environment()
        try:
            self._log = self.log_path.open("ab", buffering=0)
            self._process = await asyncio.create_subprocess_exec(
                str(self.python),
                "-m",
                "loanreview.mcp_server",
                "--transport",
                "http",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                cwd=REPO,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=self._log,
                stderr=self._log,
            )
            await self._wait_ready()
            return self
        except BaseException:
            await self.close()
            raise

    async def _wait_ready(self) -> None:
        assert self._process is not None
        deadline = asyncio.get_running_loop().time() + self.startup_timeout
        async with httpx.AsyncClient(trust_env=False, timeout=0.5) as client:
            while asyncio.get_running_loop().time() < deadline:
                if self._process.returncode is not None:
                    raise McpProcessError(f"本次 MCP 子进程已退出；请查看本地日志 {self.log_path}")
                try:
                    response = await client.get(f"{self.base_url}/health")
                    expected = {"ok": True, "service": "lr", "pid": self._process.pid}
                    if response.status_code == 200 and response.json() == expected and self._process.returncode is None:
                        return
                except (httpx.HTTPError, ValueError):
                    pass
                await asyncio.sleep(0.05)
        raise McpProcessError(f"本次 MCP 服务未在时限内就绪；请查看本地日志 {self.log_path}")

    async def check_tools(self, tokens: dict[str, str]) -> dict[str, int]:
        """Discover real endpoints with host-issued case/run credentials, never log tokens."""
        if self._process is None or self._process.returncode is not None:
            raise McpProcessError("本次 MCP 子进程未运行")
        cards = load_all()
        if (
            set(tokens) != set(cards)
            or len(set(tokens.values())) != len(cards)
            or any(not value for value in tokens.values())
        ):
            raise ValueError("工具发现必须使用六个独立的本次运行凭据")
        counts = {}
        for role, card in cards.items():
            try:
                async with Client(self.mcp_url(role), auth=tokens[role], timeout=5) as client:
                    names = {tool.name for tool in await client.list_tools()}
            except Exception:
                # Client exceptions can contain headers/URLs; do not echo them.
                raise McpProcessError(f"{role} 端点认证或工具发现失败") from None
            if names != set(card.tools):
                raise McpProcessError(f"{role} 端点工具与角色卡不一致")
            counts[role] = len(names)
        return counts

    async def close(self) -> None:
        process = self._process
        try:
            if process is not None and process.returncode is None:
                with suppress(ProcessLookupError):
                    process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=self.shutdown_timeout)
                except TimeoutError:
                    with suppress(ProcessLookupError):
                        process.kill()
                    await process.wait()
        finally:
            if self._log is not None:
                self._log.close()
                self._log = None

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    def case_state(self, case_id: str | None = None) -> dict[str, Any] | None:
        """Read a consistent SQLite snapshot without creating a database or repository."""
        if not self.database.is_file():
            return None
        # as_uri escapes spaces, '?' and '#'; mode=ro cannot create or modify the DB.
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=2)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only=ON")
            connection.execute("BEGIN")
            if case_id is None:
                row = connection.execute("SELECT * FROM cases ORDER BY created_at DESC, case_id LIMIT 1").fetchone()
            else:
                row = connection.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
            if row is None:
                return None
            identifier = row["case_id"]
            findings = connection.execute(
                "SELECT payload FROM findings AS f WHERE case_id=? AND NOT EXISTS "
                "(SELECT 1 FROM findings AS newer WHERE newer.case_id=f.case_id AND newer.supersedes=f.finding_id) "
                "ORDER BY check_id, subject_key, finding_id",
                (identifier,),
            ).fetchall()
            decisions = connection.execute(
                "SELECT payload FROM human_decisions WHERE case_id=? ORDER BY decision_id",
                (identifier,),
            ).fetchall()
            pending = connection.execute(
                "SELECT COUNT(*) FROM human_queue WHERE case_id=? AND resolved_by IS NULL",
                (identifier,),
            ).fetchone()[0]
            return {
                "case_id": identifier,
                "status": row["status"],
                "pending_human": pending,
                "findings": [json.loads(item["payload"]) for item in findings],
                "decisions": [json.loads(item["payload"]) for item in decisions],
                "report": json.loads(row["report_json"]) if row["report_json"] else None,
            }
