"""Deployment invariants: no implicit config copy, bounded one-process service."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_container_uses_frozen_dependencies_and_explicit_inputs():
    text = (ROOT / "Dockerfile").read_text()
    assert "uv sync --frozen" in text
    assert "npm ci" in text
    assert "COPY . " not in text and "COPY . /" not in text
    assert "USER loanreview" in text
    assert "mkdir -p /app/var /app/logs" in text
    assert "chown loanreview:loanreview /app/var /app/logs" in text
    ignore = (ROOT / ".dockerignore").read_text().splitlines()
    assert ignore[0] == "**"
    assert not any(line.startswith("!data/") and "test" in line for line in ignore)
    assert "**/.env*" in ignore
    assert "**/*truth*.json" in ignore


def test_compose_persists_state_limits_resources_and_exposes_only_loopback():
    config = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    app = config["services"]["workbench"]
    assert app["restart"] == "unless-stopped"
    assert app["ports"] == ["127.0.0.1:${LR_WEB_PORT:-8000}:8000"]
    assert "lr_web_state:/app/var" in app["volumes"]
    assert app["logging"]["options"]["max-size"] == "10m"
    assert app["logging"]["options"]["max-file"] == "3"
    assert app["mem_limit"] == "4g"
    assert app["pids_limit"] == 256
    assert app["healthcheck"]["test"][0] == "CMD"
    assert "LR_WEB_ACCESS_PASSWORD" not in app["environment"]


def test_compose_cannot_accidentally_load_repository_legacy_env():
    config = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    app = config["services"]["workbench"]
    assert app["env_file"] == ["${LR_DEPLOY_ENV_FILE:-.local/demo.env}"]
    example = (ROOT / "deploy" / ".env.example").read_text()
    assert "LR_WEB_ACCESS_PASSWORD=\n" in example
    assert "LR_WEB_SECURE_COOKIE=false" in example
    assert "LR_TOOL_MODELS_ENABLED=false" in example
