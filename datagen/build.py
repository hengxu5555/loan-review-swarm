"""Build the isolated v2 synthetic development/evolution corpus, never held-out data."""

from __future__ import annotations

import argparse
import copy
import json
from hashlib import sha256
from pathlib import Path
from random import Random

import yaml

from . import names
from .defects import apply as apply_defects
from .generate import configure_evolution
from .ground_truth import make_ground_truth
from .render_v2 import render_document
from .scan import scan_pdf
from .templates import make_documents
from .traps import apply as apply_traps
from .truth import make_truth

SCENARIOS = Path(__file__).with_name("scenarios")
V2_TRAPS = {
    "dev-001": ["misfiled_doc"],
    "dev-002": ["scan_typo", "faint_seal"],
    "dev-003": ["amount_case_conflict", "near_synonym_item"],
    "dev-004": ["long_contract"],
}


def scenarios(split: str) -> dict:
    if split not in {"dev", "evolution"}:
        raise ValueError("only development and evolution generation are enabled")
    config = yaml.safe_load((SCENARIOS / f"{split}.yaml").read_text())
    for case in config["cases"]:
        case["traps"] = V2_TRAPS.get(case["id"], [])
        if case["id"] in {"dev-002", "dev-005"}:
            case["template"] = "liquidity_entrusted_mortgage"
        if case["id"] == "dev-004":
            case["template"] = "liquidity_self_guarantee"
    return config


def _write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def prepared_case(case: dict, seed: int) -> tuple[list[dict], list[dict]]:
    docs = make_documents(case["id"], case["template"], Random(seed))
    registry = apply_defects(docs, case["defects"])
    if "evolution" in case:
        configure_evolution(docs, case["evolution"])
        rng = Random(case["evolution"]["supplier_serial"])
        seller, uscc, account = names.company(rng, industry="钢材"), names.invalid_uscc(rng), names.account(rng)
        for doc in docs:
            fields, kind = doc["fields"], doc["doc_type"]
            if kind == "invoice":
                fields.update(seller_name=seller, seller_uscc=uscc)
            elif kind == "trade_contract":
                fields.update(seller_name=seller, seller_account=account)
            elif kind == "entrusted_payment_application":
                fields.update(payee_name=seller, payee_account=account)
            elif kind == "payee_account":
                fields.update(name=seller, account=account)
            elif kind == "payee_license":
                fields.update(name=seller, uscc=uscc)
    for index, doc in enumerate(docs, 1):
        doc["doc_id"] = f"v2:{case['id']}:{index:02d}"
    apply_traps(docs, case["traps"])
    for index, doc in enumerate(docs, 1):
        doc["file_name"] = f"{index:02d}.pdf"
    return docs, registry


def build(
    out: str | Path = "data/v2", splits: tuple[str, ...] = ("dev", "evolution"), *, only: tuple[str, ...] = ()
) -> list[Path]:
    out = Path(out).resolve()
    if set(splits) - {"dev", "evolution"} or "test" in out.parts:
        raise ValueError("held-out data is not available to the development generator")
    if out == Path("data").resolve():
        raise ValueError("use data/v2 to preserve the legacy corpus")
    generated = []
    for split in splits:
        config = scenarios(split)
        for index, original in enumerate(config["cases"], 1):
            case = copy.deepcopy(original)
            if only and case["id"] not in only:
                continue
            seed = int(sha256(f"v2:{config['seed']}:{case['id']}".encode()).hexdigest()[:16], 16)
            docs, registry = prepared_case(case, seed)
            root = out / split / case["id"]
            prior = root / "manifest.json"
            if (
                root.exists()
                and any(root.iterdir())
                and (not prior.exists() or json.loads(prior.read_text()).get("schema") != "synthetic-manifest-v2")
            ):
                raise ValueError(f"refusing to overwrite non-v2 material: {root}")
            (root / "docs").mkdir(parents=True, exist_ok=True)
            for old in (root / "docs").glob("*.pdf"):
                old.unlink()
            layout = "a" if index % 2 else "b"
            manifest = {
                "schema": "synthetic-manifest-v2",
                "synthetic": True,
                "case_id": case["id"],
                "review_date": "2026-09-10",
                "seed": seed,
                "files": [],
            }
            logs = {}
            for doc in docs:
                path = root / "docs" / doc["file_name"]
                pages, log = render_document(path, doc, case["id"], layout)
                logs[doc["file_name"]] = log
                appended = []
                for item in doc.get("appended_documents", []):
                    used_pages = [
                        entry["page"]
                        for entries in log.values()
                        for entry in entries
                        if entry["doc_id"] == item["doc_id"]
                    ]
                    appended.append(
                        {
                            "doc_id": item["doc_id"],
                            "doc_type": item["doc_type"],
                            "page_start": min(used_pages),
                            "page_end": pages,
                        }
                    )
                manifest["files"].append(
                    {
                        "file": doc["file_name"],
                        "doc_id": doc["doc_id"],
                        "doc_type": doc["doc_type"],
                        "version": doc["version_label"],
                        "pages": pages,
                        "layout": layout,
                        "scanned_pages": [],
                        "appended_docs": appended,
                    }
                )
            candidates = [(file["file"], page) for file in manifest["files"] for page in range(1, file["pages"] + 1)]
            forced = {
                (doc["file_name"], manifest["files"][i]["pages"]) for i, doc in enumerate(docs) if doc.get("force_scan")
            }
            Random(seed).shuffle(candidates)
            target = max(len(forced), round(len(candidates) * 0.2))
            selected = set(forced)
            for candidate in candidates:
                if len(selected) >= target:
                    break
                selected.add(candidate)
            for doc, file in zip(docs, manifest["files"], strict=True):
                path = root / "docs" / file["file"]
                file["scanned_pages"] = sorted(page for name, page in selected if name == file["file"])
                if file["scanned_pages"]:
                    scan_pdf(path, file["scanned_pages"], seed=seed, noise_heavy=doc.get("noise_heavy", False))
                file["sha256"] = sha256(path.read_bytes()).hexdigest()
            facts = make_truth(case["id"], docs, manifest, logs, registry)
            truth = make_ground_truth(case, split, docs, logs)
            _write(root / "manifest.json", manifest)
            _write(root / "render_log.json", logs)
            _write(root / "facts_truth.json", facts.model_dump(mode="json"))
            _write(root / "ground_truth.json", truth.model_dump(mode="json"))
            _write(
                root / "evaluation_context.json",
                {"synthetic": True, "invoice_registry": registry, "entrusted_payment_threshold": "500000.00"},
            )
            _write(root / "scenario.json", {"schema": "synthetic-scenario-v2", "seed": seed, **case})
            generated.append(root)
    if only and set(only) != {path.name for path in generated}:
        raise ValueError("unknown case selector")
    return generated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="data/v2")
    parser.add_argument("--split", choices=["all", "dev", "evolution"], default="all")
    parser.add_argument("--only", default="", help="comma-separated case identifiers")
    args = parser.parse_args()
    paths = build(
        args.out,
        ("dev", "evolution") if args.split == "all" else (args.split,),
        only=tuple(filter(None, args.only.split(","))),
    )
    print(json.dumps({"cases": len(paths), "out": str(Path(args.out).resolve()), "model_calls": 0}))


if __name__ == "__main__":
    main()
