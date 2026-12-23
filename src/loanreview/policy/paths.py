"""Derive the DSL path allowlist from the authoritative Pydantic schema."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from loanreview.schemas import CaseFacts


@lru_cache(maxsize=1)
def allowed_paths() -> set[str]:
    schema = CaseFacts.model_json_schema()
    definitions = schema.get("$defs", {})
    found: set[str] = set()

    def walk(node: dict[str, Any], prefix: str, ancestors: frozenset[str]) -> None:
        ref = node.get("$ref")
        if ref:
            if ref in ancestors:
                return
            walk(definitions[ref.split("/")[-1]], prefix, ancestors | {ref})
        elif "properties" in node:
            for key, child in node["properties"].items():
                walk(child, f"{prefix}.{key}" if prefix else key, ancestors)
        elif "items" in node:
            walk(node["items"], prefix + "[*]", ancestors)
        elif "anyOf" in node:
            for variant in node["anyOf"]:
                if variant.get("type") != "null":
                    walk(variant, prefix, ancestors)
        elif prefix and node.get("type") != "object":
            found.add(prefix)

    walk(schema, "", frozenset())
    return found
