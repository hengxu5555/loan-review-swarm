"""ORC-T1 transport probe only; actor echo is never authentication."""

from typing import Any

from fastmcp import FastMCP


def build_probe() -> FastMCP:
    server = FastMCP("lr-probe")

    @server.tool
    def echo(text: str) -> dict[str, Any]:
        return {"text": text}

    @server.tool
    def whoami(actor: str) -> dict[str, Any]:
        return {"untrusted_actor_echo": actor, "authenticated": False}

    @server.tool
    def needs_ok() -> dict[str, Any]:
        # This probe never accepts a model's approved flag. Actual approval
        # and one-use execution are tested against confirmations.py.
        return {"ok": False, "error": {"code": "E_STATE", "message": "离线探针没有人工确认来源"}}

    return server


if __name__ == "__main__":
    build_probe().run(transport="stdio")
