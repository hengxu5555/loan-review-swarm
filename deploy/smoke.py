"""Disposable Docker smoke check. Does not configure or call any external model."""

from __future__ import annotations

import argparse
import io
import json
import os
import secrets
import subprocess
import time
from pathlib import Path

import httpx
from pypdf import PdfWriter


def docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True, stderr=subprocess.STDOUT, timeout=180).strip()


def wait_ready(client: httpx.Client) -> dict:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            result = client.get("/api/v2/health")
            if result.status_code == 200:
                return result.json()
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError("container health did not become ready within 90 seconds")


def run(image: str, port: int) -> dict:
    name = "lr-delivery-smoke-" + secrets.token_hex(4)
    volume = name + "-state"
    password = secrets.token_urlsafe(32)
    environment = os.environ.copy()
    environment["LR_WEB_ACCESS_PASSWORD"] = password
    started = time.monotonic()
    checks = []
    try:
        docker("volume", "create", volume)
        subprocess.run(
            ["docker", "run", "--detach", "--name", name, "--env", "LR_WEB_ACCESS_PASSWORD",
             "--publish", f"127.0.0.1:{port}:8000", "--volume", f"{volume}:/app/var", image],
            env=environment, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=90,
        )
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5) as first:
            health = wait_ready(first)
            assert health["runtime"] == "real_sdk" and not health["models_configured"]
            checks.append("real_sdk_entry_with_models_unconfigured")
            assert first.get("/").status_code == 200
            assert first.get("/runs/smoke/replay").status_code == 200
            assert first.get("/api/v2/runs").status_code == 401
            assert first.get("/.env").status_code == 404
            checks.append("spa_routes_and_private_paths")
            result = first.post("/api/v2/session", json={"password": password})
            assert result.status_code == 200
            session = result.json()
            cookie = result.headers["set-cookie"].lower()
            assert "httponly" in cookie and "samesite=strict" in cookie
            samples = first.get("/api/v2/samples").json()
            assert samples["count"] == 26
            assert {item["split"] for item in samples["items"]} == {"dev", "evolution"}
            checks.append("login_cookie_and_26_synthetic_samples")
            request = {"sample_id": "dev-001", "mode": "team", "review_date": "2026-09-10"}
            assert first.post("/api/v2/runs", json=request).status_code == 403
            headers = {"X-CSRF-Token": session["csrf_token"]}
            result = first.post("/api/v2/runs", json=request, headers=headers)
            assert result.status_code == 503 and result.json()["detail"]["code"] == "MODEL_NOT_CONFIGURED"
            assert first.get("/api/v2/runs").json()["count"] == 0
            checks.append("csrf_and_no_fake_run_without_models")
            writer = PdfWriter()
            writer.add_blank_page(width=400, height=500)
            pdf = io.BytesIO()
            writer.write(pdf)
            result = first.post("/api/v2/uploads", files={"file": ("synthetic.pdf", pdf.getvalue(), "application/pdf")},
                                data={"review_date": "2026-09-10"}, headers=headers)
            assert result.status_code == 201, result.status_code
            assert result.json()["pages"] == 1
            checks.append("synthetic_upload_validation")
            with httpx.Client(base_url=str(first.base_url), timeout=5) as second:
                other = second.post("/api/v2/session", json={"password": password}).json()
                assert other["session_id"] != session["session_id"]
                assert second.get("/api/v2/runs").json()["count"] == 0
            checks.append("independent_sessions")
            docker("restart", "--time", "15", name)
            wait_ready(first)
            assert first.get("/api/v2/session").json()["session_id"] == session["session_id"]
            assert first.get("/api/v2/runs").json()["count"] == 0
            checks.append("restart_preserves_session_without_starting_models")
        probe = docker("exec", name, "python", "-c",
                       "import json,os,importlib.metadata; from pathlib import Path; "
                       "print(json.dumps({'uid':os.getuid(),'sdk':importlib.metadata.version('openjiuwen'),"
                       "'dotenv':Path('/app/.env').exists(),'sealed':Path('/app/data/v2/test').exists(),"
                       "'answers':len(list(Path('/app/data').rglob('*truth*.json')))}))")
        facts = json.loads(probe)
        assert facts["uid"] != 0 and facts["sdk"] == "0.1.22"
        assert not facts["dotenv"] and not facts["sealed"] and facts["answers"] == 0
        checks.append("non_root_sdk_022_no_env_no_sealed_no_answers")
        # The HTTP entry imports SDK team builders lazily. Exercise that separate
        # boundary as the actual unprivileged image user with networking disabled.
        docker("run", "--rm", "--network", "none", image, "python", "-c",
               "from openjiuwen.agent_teams import TeamAgentSpec; print('sdk_team_import_passed')")
        checks.append("real_sdk_team_import_non_root_without_network")
        architecture = docker("image", "inspect", image, "--format", "{{.Architecture}}")
        return {"status": "passed", "execution": "docker_http_smoke", "model_executed": False,
                "architecture": architecture, "seconds": round(time.monotonic() - started, 2), "checks": checks,
                "not_verified": ["real model runs", "40 minute reviewer stability", "independent clean machine"]}
    finally:
        subprocess.run(["docker", "rm", "--force", name], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60, check=False)
        subprocess.run(["docker", "volume", "rm", volume], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60, check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="loan-review-demo:local")
    parser.add_argument("--port", type=int, default=18088)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.image, args.port)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
