from pathlib import Path

from fastapi.testclient import TestClient

from loanreview.api.app import create_app
from loanreview.config import Settings


def test_embedded_mcp_requires_auth_and_capabilities_are_explicit(tmp_path):
    config = Settings(
        _env_file=None,
        db_url=f"sqlite:///{tmp_path}/api.db",
        var_dir=tmp_path,
        data_dir=Path("data"),
        entrusted_payment_threshold="500000",
        demo_seal_detection=True,
    )
    with TestClient(create_app(config)) as client:
        health = client.get("/api/health").json()
        assert health["capabilities"]["llm"] is False
        assert health["capabilities"]["swarm"] is False
        assert "可见性" in health["capability_notes"]["seals"]
        response = client.post(
            "/mcp/",
            headers={"accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert response.status_code == 401
        imported = client.post("/api/cases", json={"sample": "dev-013"})
        assert imported.status_code == 201, imported.text
        reviewed = client.post("/api/cases/dev-013/review", json={"mode": "pipeline"})
        assert reviewed.status_code == 202
        findings = client.get("/api/cases/dev-013/findings").json()["items"]
        seals = [f for f in findings if f["check_id"] == "C-CON-005"]
        assert len(seals) == 9 and any(f["status"] == "fail" for f in seals)
        assert all(f["status"] in {"pass", "fail"} for f in seals)
        assert all("不证明" in f["message"] for f in seals)
        methods = client.get("/api/skills").json()["items"]
        assert methods
        detail = client.get(f"/api/skills/{methods[0]['name']}").json()
        assert detail["content"] and detail["entries"] == 0
        assert client.get("/api/skills/nonexistent").status_code == 404
