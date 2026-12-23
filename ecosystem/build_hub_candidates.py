"""Prepare the six marketplace layouts from flat assets and copy the four skill packages.
Usage: python ecosystem/build_hub_candidates.py OUTSIDE_THE_REPO
This program never uploads, authenticates or contacts a network service.
"""

import argparse
import json
import shutil
from pathlib import Path

import yaml

DISPLAY = {
    "corporate-loan-review-team": (
        "agent-group",
        "对公放款审核专家团",
        "协同六个审核角色，按原文证据核验单据并将争议交给审核员。依赖共享案件宿主。",
    ),
    "loan-document-clerk": (
        "agent-template",
        "单据录入员",
        "整理夹带单据，按原页和行号登记字段，缺少证据时退回核对。依赖放款审核连接器。",
    ),
    "payment-purpose-reviewer": (
        "agent-template",
        "支付用途审查员",
        "对照支付申请、交易合同和发票核验用途及金额，提交需补证据的条目。依赖放款审核连接器。",
    ),
    "strict-confirm-rail": (
        "agent-plugin",
        "一次性人工确认",
        "将确认绑定到本次操作、参数、资源版本和会话，拒绝越权复用。需要可信宿主注入确认服务。",
    ),
    "evidence-doc-reader": (
        "agent-mcp",
        "通用证据文档读取器",
        "面向 PDF 和图片，提供稳定行号、原文检索、页图读取和引用核对，默认关闭 OCR。",
    ),
    "loan-review-mcp": (
        "agent-mcp",
        "放款审核连接器",
        "按六个角色分配工具并共享同一案卷。无法取得可信人工确认时，拒绝敏感操作。",
    ),
}


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build(src, out):
    if out.exists() or out.resolve().is_relative_to(src.resolve()):
        raise ValueError("Choose a new output directory outside the assets.")
    out.mkdir(parents=True)
    for folder in sorted(src.iterdir()):
        if not folder.is_dir() or folder.name.startswith((".", "_")):
            continue
        name = folder.name
        root = out / name
        dest = root / name if name in DISPLAY else root
        if any(x.is_symlink() for x in [folder, *folder.rglob("*")]):
            raise ValueError("Symlink not allowed")
        shutil.copytree(
            folder, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", ".pytest_cache")
        )
        if name in DISPLAY:
            typ, title, desc = DISPLAY[name]
            obj = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
            info = {
                "name": name,
                "version": obj["version"],
                "display_name": title,
                "description": desc,
                "runtime": {"type": typ},
                "metadata": {"author": "奔向AGI", "tags": ["evidence", "review"]},
            }
            (root / "plugin.yaml").write_text(
                yaml.safe_dump(info, sort_keys=False, allow_unicode=True), encoding="utf-8"
            )
            if typ == "agent-mcp":
                conf = dest / obj["integration"]["file"]
                raw = json.loads(conf.read_text(encoding="utf-8"))
                assert raw.get("command") and "mcpServers" not in raw
                key = "lr" if name == "loan-review-mcp" else name
                dump(conf, {"mcpServers": {key: raw}})
            (root / "README.md").write_text(
                f"# {title}\n\n{desc}\n\n"
                f"[依赖、使用示例及验证方法]({name}/README.md) · [许可]({name}/LICENSE)\n\n"
                f"运行所需的文件都位于内层 {name} 目录。官方 CLI 在外层目录校验。"
                "此包用于本地复核，尚未进行原生宿主安装验收。\n",
                encoding="utf-8",
            )
            rd = dest / "README.md"
            rd.write_text(
                rd.read_text(encoding="utf-8").replace(
                    "agentichub validate <本目录>", "agentichub validate <外层目录>"
                ),
                encoding="utf-8",
            )
        elif name == "loan-disbursement-review":
            rd = dest / "README.md"
            rd.write_text(
                rd.read_text(encoding="utf-8").replace("CLI/native 尚未运行", "原生宿主验收仍待进行"), encoding="utf-8"
            )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("output", type=Path)
    ap.add_argument("--source", type=Path, default=Path(__file__).resolve().parent / "assets")
    a = ap.parse_args()
    build(a.source, a.output)
