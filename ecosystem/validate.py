"""Local invariant check; deliberately not a replacement for agentichub validate."""

import hashlib
import json
import re
from pathlib import Path

import yaml

NAMES = {
    "loan-disbursement-review",
    "loan-review-mcp",
    "corporate-loan-review-team",
    "strict-confirm-rail",
    "cn-amount-date-check",
    "evidence-grounded-extraction",
    "credit-approval-conditions",
    "loan-document-clerk",
    "payment-purpose-reviewer",
    "evidence-doc-reader",
}


def validate(root: Path) -> list[str]:
    errors = []
    assets = root / "ecosystem/assets"
    for name in sorted(NAMES):
        path = assets / name
        for required in ("README.md", "LICENSE", "validation.json"):
            if not (path / required).is_file():
                errors.append(f"{name}/{required}: missing")
        for item in path.rglob("*"):
            if item.is_symlink():
                errors.append(f"{item}: symlink forbidden")
        try:
            if (path / "SKILL.md").exists():
                data = yaml.safe_load((path / "SKILL.md").read_text().split("---", 2)[1])
                assert data["name"] == name
                if name == "loan-disbursement-review":
                    assert data["kind"] == "swarm-skill"
                    assert len({x["id"] for x in data["roles"]}) == 6
                    for file in ("workflow.md", "bind.md", "dependencies.yaml", "scripts/workflow.py"):
                        assert (path / file).is_file()
            else:
                data = json.loads((path / "manifest.json").read_text())
                assert data.get("id", data.get("name")) == name
                assert data["package_type"] in {"mcp", "plugin", "agent_group", "agent_template"}
            assert re.fullmatch(r"\d+\.\d+\.\d+", data["version"])
            if name == "corporate-loan-review-team":
                assert len(set(data["agents"])) == 6 and "leader" in data["agents"]
                for agent in data["agents"]:
                    assert (path / "agents" / agent / "manifest.json").is_file()
            if name in {"loan-review-mcp", "evidence-doc-reader"}:
                mcp = json.loads((path / "mcp.json").read_text())
                schema = json.loads((path / "token-schema.json").read_text())
                variables = set(re.findall(r"\$\{([A-Z_]+)\}", json.dumps(mcp)))
                assert variables == {field["key"] for field in schema["fields"]}
                assert mcp["command"]
                if name == "loan-review-mcp":
                    assert "--role" in mcp["args"] and "--grant-file" in mcp["args"]
            if name in {"loan-document-clerk", "payment-purpose-reviewer"}:
                assert data["persona"]["dir"] == "persona"
                assert (path / "persona/role.md").is_file()
                assert data["mcps"] == [{"dir": "connectors/lr"}]
            if name == "evidence-doc-reader":
                provenance = json.loads((path / "provenance.json").read_text())
                for entry in provenance["files"]:
                    assert hashlib.sha256((root / entry["source"]).read_bytes()).hexdigest() == entry["source_sha256"]
                    assert (
                        hashlib.sha256((path / entry["generated"]).read_bytes()).hexdigest()
                        == entry["generated_sha256"]
                    )
        except (OSError, ValueError, KeyError, AssertionError) as exc:
            errors.append(f"{name}: invalid package {type(exc).__name__}")
    workflow = assets / "loan-disbursement-review/scripts/workflow.py"
    if workflow.is_file() and workflow.read_bytes() != (root / "flows/loan_review.py").read_bytes():
        errors.append("workflow copy drifted; run ecosystem/build_assets.py")
    return errors


if __name__ == "__main__":
    found = validate(Path(__file__).resolve().parents[1])
    print(json.dumps({"local_errors": found, "hub_validation": "not_run"}, ensure_ascii=False))
    raise SystemExit(bool(found))
