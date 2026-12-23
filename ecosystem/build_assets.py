"""Refresh canonical copies and local packaging metadata; never installs/publishes."""

import hashlib
import importlib.metadata
import json
import shutil
from pathlib import Path

from loanreview.harness.roles import load_all
from loanreview.schemas.tool_io import TOOL_INPUTS

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "ecosystem/assets"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def copy_tree(source, destination):
    shutil.copytree(source, destination, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def build():
    cards = load_all()
    swarm = ASSETS / "loan-disbursement-review"
    workflow = ROOT / "skills/loan-disbursement-review/scripts/workflow.py"
    workflow.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "flows/loan_review.py", workflow)
    copy_tree(ROOT / "skills/loan-disbursement-review", swarm)
    for card in cards.values():
        copy_tree(ROOT / "skills" / card.skills[0], swarm / "references/skills" / card.skills[0])
    connector = ASSETS / "loan-review-mcp"
    write(
        connector / "manifest.json",
        {
            "version": "0.1.0",
            "package_type": "mcp",
            "id": connector.name,
            "name": "放款审核 lr 连接器",
            "description": "25工具，按固定角色裁剪；通用stdio无可信人审桥时ASK拒绝",
            "integration": {"type": "stdio-mcp", "file": "mcp.json"},
            "credentials": {"type": "token"},
            "category": "Finance",
            "source": "local",
        },
    )
    environment = {
        "PYTHONPATH": "${LR_REPO_ROOT}/src",
        "LR_HOME": "${LR_HOME}",
        "LR_ALLOWED_ROOTS": "${LR_ALLOWED_ROOTS}",
        "LR_MCP_EXPLICIT_CONFIG": "1",
        "LLM_ENABLED": "false",
        "OCR_BACKEND": "none",
        "SKILL_EVOLUTION_ENABLED": "false",
        "LR_MODEL_JUDGE__API_BASE": "${LR_JUDGE_API_BASE}",
        "LR_MODEL_JUDGE__API_KEY": "${LR_JUDGE_API_KEY}",
        "LR_MODEL_JUDGE__MODEL": "${LR_JUDGE_MODEL}",
    }
    write(
        connector / "mcp.json",
        {
            "command": "${LR_PYTHON}",
            "args": [
                "-m",
                "loanreview.mcp_server",
                "--transport",
                "stdio",
                "--role",
                "${LR_ROLE}",
                "--case-path",
                "${LR_CASE_PATH}",
            ],
            "env": environment,
        },
    )
    fields = [
        ("LR_PYTHON", "已安装项目依赖的Python绝对路径", True),
        ("LR_REPO_ROOT", "源码分发根目录绝对路径", True),
        ("LR_CASE_PATH", "合成dev材料包绝对路径", True),
        ("LR_ROLE", "固定角色，必须选六角色之一", True),
        ("LR_HOME", "本连接器独立状态目录", True),
        ("LR_ALLOWED_ROOTS", "授权合成材料根目录，以冒号分隔", True),
        ("LR_JUDGE_API_BASE", "可选OpenAI兼容判定模型地址", False),
        ("LR_JUDGE_API_KEY", "可选判定模型密钥，仅由负责人输入", False),
        ("LR_JUDGE_MODEL", "可选判定模型ID", False),
    ]
    write(
        connector / "token-schema.json",
        {
            "title": "本地lr配置（模型默认关闭）",
            "fields": [
                {"key": key, "label": label, "type": "password" if key.endswith("API_KEY") else "text", "required": req}
                for key, label, req in fields
            ],
        },
    )
    write(connector / "tools.json", {name: schema.model_json_schema() for name, schema in TOOL_INPUTS.items()})
    write(connector / "roles.json", {key: card.tools for key, card in cards.items()})
    # Retain the old per-process mode explicitly; the default now connects to an
    # existing host run, rather than silently starting one run per member.
    shutil.copyfile(connector / "mcp.json", connector / "mcp.standalone.json")
    shared = {
        "command": "${LR_PYTHON}",
        "args": [
            "${LR_REPO_ROOT}/ecosystem/assets/loan-review-mcp/scripts/shared_runtime.py",
            "serve",
            "--role",
            "${LR_ROLE}",
            "--grant-file",
            "${LR_SESSION_DIR}/grants/${LR_ROLE}.json",
        ],
        "env": {
            "PYTHONPATH": "${LR_REPO_ROOT}/src",
            "LR_MCP_EXPLICIT_CONFIG": "1",
            "LLM_ENABLED": "false",
            "OCR_BACKEND": "none",
            "SKILL_EVOLUTION_ENABLED": "false",
        },
    }
    shutil.copyfile(connector / "token-schema.json", connector / "token-schema.standalone.json")
    write(connector / "mcp.json", shared)
    shared_schema = {
        "title": "已有运行的角色连接（本地模型工具关闭）",
        "fields": [
            {"key": key, "label": label, "type": "text", "required": True}
            for key, label in [
                ("LR_PYTHON", "SDK0.1.22项目环境Python"),
                ("LR_REPO_ROOT", "完整项目源码根目录"),
                ("LR_SESSION_DIR", "可信宿主prepare创建的session目录"),
                ("LR_ROLE", "本连接器固定角色"),
            ]
        ],
    }
    write(connector / "token-schema.json", shared_schema)
    team = ASSETS / "corporate-loan-review-team"
    instruction = (
        "主审协调录入→条件拆解→三路审查→条件收尾→人审→意见书草稿；原文有据才入账。"
        "六成员须由可信宿主绑定同一case/run的独立角色凭据；未建立共享运行时停止，不并起六个stdio冒充团队。"
        "decision_record/policy_activate/report_finalize必须经逐次人审。"
    )
    names = ["leader" if role == "chief_reviewer" else role.replace("_", "-") for role in cards]
    write(
        team / "manifest.json",
        {
            "version": "0.1.0",
            "package_type": "agent_group",
            "name": team.name,
            "description": "主审与五名成员的对公贷款审核专家团；宿主接线待验证",
            "instruction": instruction,
            "agents": names,
            "skills": [],
            "tags": ["finance", "evidence", "human-review"],
        },
    )
    for (role, card), name in zip(cards.items(), names, strict=True):
        target = team / "agents" / name
        write(
            target / "manifest.json",
            {
                "version": "0.1.0",
                "package_type": "agent_template",
                "name": name,
                "description": card.desc,
                "persona": {"dir": "persona"},
                "skills": [{"dir": "skills/" + card.skills[0], "mode": "all"}],
                "metadata": {"loanreview_role": role, "capability_tags": card.tools},
            },
        )
        (target / "persona").mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "agents/roles" / (role + ".md"), target / "persona/role.md")
        copy_tree(ROOT / "skills" / card.skills[0], target / "skills" / card.skills[0])
        attach_connector(target, role, shared, shared_schema)
    for package, role in (("loan-document-clerk", "doc_clerk"), ("payment-purpose-reviewer", "payment_reviewer")):
        target = ASSETS / package
        card = cards[role]
        write(
            target / "manifest.json",
            {
                "version": "0.1.0",
                "package_type": "agent_template",
                "name": package,
                "description": card.desc,
                "persona": {"dir": "persona"},
                "skills": [{"dir": "skills/" + card.skills[0], "mode": "all"}],
                "mcps": [{"dir": "connectors/lr"}],
                "metadata": {"loanreview_role": role, "capability_tags": card.tools},
            },
        )
        (target / "persona").mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "agents/roles" / (role + ".md"), target / "persona/role.md")
        copy_tree(ROOT / "skills" / card.skills[0], target / "skills" / card.skills[0])
        attach_connector(target, role, shared, shared_schema)
    condition = ASSETS / "credit-approval-conditions/references"
    condition.mkdir(parents=True, exist_ok=True)
    for name in ("lr-condition", "lr-conditions"):
        shutil.copyfile(ROOT / "skills" / name / "SKILL.md", condition / (name + ".md"))
    build_reader()
    plugin = ASSETS / "strict-confirm-rail"
    write(
        plugin / "manifest.json",
        {
            "version": "0.1.0",
            "package_type": "plugin",
            "id": plugin.name,
            "name": "严格一次性确认Rail",
            "description": "可信宿主注入作用域、快照与确认账本；拒绝记住同意和重放",
            "rails": [{"file": "scripts/strict_confirm.py", "class": "StrictConfirmRail"}],
        },
    )
    for package in ASSETS.iterdir():
        if package.is_dir():
            shutil.copyfile(ROOT / "LICENSE", package / "LICENSE")
            write(
                package / "validation.json",
                {
                    "schema": "local-ecosystem-validation-v1",
                    "sdk": "0.1.22",
                    "status": "local_review_candidate",
                    "hub_published": False,
                    "hub_cli_validated": False,
                    "native_host_validated": False,
                    "real_model_validated": False,
                },
            )


def attach_connector(target, role, shared, shared_schema):
    value = json.loads(json.dumps(shared).replace("${LR_ROLE}", role))
    nested = target / "connectors/lr"
    write(nested / "mcp.json", value)
    write(
        nested / "token-schema.json",
        {**shared_schema, "fields": [field for field in shared_schema["fields"] if field["key"] != "LR_ROLE"]},
    )
    write(
        nested / "manifest.json",
        {
            "version": "0.1.0",
            "package_type": "mcp",
            "id": "lr",
            "name": "固定角色lr",
            "description": "仅连接宿主已有run，逐次校验作用域和撤销",
            "integration": {"type": "stdio-mcp", "file": "mcp.json"},
            "credentials": {"type": "token"},
        },
    )
    manifest_path = target / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["mcps"] = [{"dir": "connectors/lr"}]
    write(manifest_path, manifest)


def build_reader():
    target = ASSETS / "evidence-doc-reader"
    core = target / "scripts/evidence_core"
    core.mkdir(parents=True, exist_ok=True)
    (core / "__init__.py").write_text('"""Generic parsing primitives; generated from project parsing source."""\n')
    provenance = []
    sources = [("parsing/" + name, name) for name in ("limits.py", "render.py", "ocr.py", "pdfium_runtime.py")]
    sources.append(("docs/lines.py", "lines.py"))
    for source, name in sources:
        path = ROOT / "src/loanreview" / source
        content = path.read_text().replace("from loanreview.schemas.common import BBox", "from .models import BBox")
        content = content.replace("from loanreview.schemas.document import TextBlock", "from .models import TextBlock")
        content = content.replace("from loanreview.parsing.limits import", "from .limits import")
        content = content.replace(
            "from .limits import AGENT_LIMITS", "from .limits import DEFAULT_LIMITS as AGENT_LIMITS"
        )
        content = content.replace(
            "from .models import BBox\nfrom .models import TextBlock\n\n"
            "from .limits import DEFAULT_LIMITS, MaterialLimits, validate_image, validate_page_size",
            "from .limits import DEFAULT_LIMITS, MaterialLimits, validate_image, validate_page_size\n"
            "from .models import BBox, TextBlock",
        )
        content = content.replace(
            "from .models import BBox\n\nfrom .limits import DEFAULT_LIMITS as AGENT_LIMITS",
            "from .limits import DEFAULT_LIMITS as AGENT_LIMITS\nfrom .models import BBox",
        )
        (core / name).write_text(content)
        provenance.append(
            {
                "source": "src/loanreview/" + source,
                "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "generated": "scripts/evidence_core/" + name,
                "generated_sha256": hashlib.sha256(content.encode()).hexdigest(),
            }
        )
    write(
        target / "provenance.json",
        {"license": "Apache-2.0", "transform": "local imports and generic schemas only", "files": provenance},
    )
    dependencies = ("fastmcp", "pydantic", "pdfplumber", "pypdfium2", "Pillow")
    (target / "requirements.txt").write_text(
        "\n".join(name + "==" + importlib.metadata.version(name) for name in dependencies) + "\n"
    )
    write(
        target / "manifest.json",
        {
            "version": "0.1.0",
            "package_type": "mcp",
            "id": "evidence-doc-reader",
            "name": "通用证据文档读取器",
            "description": "PDF/图片页码行号、字面检索、页图和引用校验；不含放款规则",
            "integration": {"type": "stdio-mcp", "file": "mcp.json"},
            "credentials": {"type": "token"},
        },
    )
    write(
        target / "mcp.json",
        {
            "command": "${READER_PYTHON}",
            "args": [
                "${READER_PACKAGE}/scripts/reader.py",
                "--root",
                "${READER_DOCUMENTS}",
                "--cache-dir",
                "${READER_CACHE}",
                "--ocr",
                "none",
            ],
        },
    )
    write(
        target / "token-schema.json",
        {
            "title": "本地只读文档目录，无云凭据",
            "fields": [
                {"key": key, "label": label, "type": "text", "required": True}
                for key, label in [
                    ("READER_PYTHON", "已安装requirements的Python"),
                    ("READER_PACKAGE", "连接器目录绝对路径"),
                    ("READER_DOCUMENTS", "授权材料目录绝对路径"),
                    ("READER_CACHE", "本地临时页图目录绝对路径"),
                ]
            ],
        },
    )


if __name__ == "__main__":
    build()
