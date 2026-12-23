from pathlib import Path

import yaml

from scripts.source_scan import excluded_reason

ROOT = Path(__file__).resolve().parents[2]


def test_separate_web_job_has_locked_node_build_browser_and_synthetic_e2e():
    data = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    job = data["jobs"]["web"]
    steps = job["steps"]
    node = next(step for step in steps if step.get("uses", "").startswith("actions/setup-node@"))
    assert str(node["with"]["node-version"]) == "22"
    commands = [step["run"] for step in steps if "run" in step]
    assert "npm ci" in commands and "npm run build" in commands and "npm run test:e2e" in commands
    assert any("playwright install --with-deps chromium --only-shell" in command for command in commands)
    upload = next(step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@"))
    assert upload["if"] == "always()"
    assert set(upload["with"]["path"].splitlines()) == {"web/test-results/", "web/playwright-report/"}
    assert "${{ secrets." not in (ROOT / ".github/workflows/ci.yml").read_text()


def test_screenshots_are_not_secret_scan_source():
    assert excluded_reason(Path("web/test-results/trace.zip")) == "runtime_output"
    assert excluded_reason(Path("web/playwright-report/index.html")) == "runtime_output"
    assert excluded_reason(Path("web/e2e/workbench.spec.ts")) is None
