"""Record real SDK event metadata without model text, tool arguments or credentials."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loanreview.harness.roles import ROLE_IDS
from loanreview.security.redaction import SK_TOKEN_PATTERN, redact

SAFE_FIELDS = {
    "task_id",
    "status",
    "member_name",
    "reviewer",
    "decision",
    "review_round",
    "pass_count",
    "fail_count",
    "role",
    "old_status",
    "new_status",
    "event_type",
    "tool_name",
    "interaction_id",
    "call_id", "tool_call_id", "args_sha", "input_tokens", "output_tokens", "total_tokens",
    "react_iteration", "ok", "code", "doc_id", "pages", "check_id", "finding_id", "action",
    "comment_sha", "promote_to_policy", "approved", "protocol", "valid", "message_id",
    "assignee", "max_review_rounds", "result", "synthetic_seed", "observation_complete",
    "facts_hash", "unmatched",
}
SAFE_LISTS = {"check_ids", "field_keys", "depends_on", "reviewer_types", "p5_item_ids"}


class Trajectory:
    def __init__(self, path: Path, secrets: list[str]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path, self.secrets = path, [secret for secret in secrets if secret]
        path.touch(mode=0o600, exist_ok=False)

    def write(self, kind: str, data: dict[str, Any]) -> None:
        clean: dict[str, Any] = {}
        for key, value in data.items():
            if key == "check_stamps" and isinstance(value, dict):
                clean[key] = {cid: stamp for cid, stamp in value.items()
                              if re.fullmatch(r"C-[A-Z]+-\d{3}", str(cid))
                              and isinstance(stamp, str) and re.fullmatch(r"[0-9a-f]{64}", stamp)}
                continue
            if key == "submission_outcomes" and isinstance(value, list):
                clean[key] = [{"key": str(item.get("key", ""))[:100],
                    "accepted": item["accepted"], "reason_code": str(item.get("reason_code", ""))[:40]}
                    for item in value[:30] if isinstance(item, dict) and type(item.get("accepted")) is bool]
                continue
            if key in SAFE_LISTS and isinstance(value, list):
                clean[key] = [str(item)[:100] for item in value[:100] if isinstance(item, (str, int))]
                continue
            if key not in SAFE_FIELDS or not isinstance(value, (str, int, bool)):
                continue
            if isinstance(value, str):
                for secret in self.secrets:
                    value = value.replace(secret, "[secret]")
                if not (key.endswith(("_sha", "_hash")) and re.fullmatch(r"[0-9a-f]{64}", value)):
                    value = re.sub(rf"(?i)bearer\s+\S+|{SK_TOKEN_PATTERN}|\d{{11,}}", "[redacted]", value)
                value = value[:160]
            clean[key] = value
        # These keys have already passed the structural allowlist. Redact values
        # recursively without mistaking numeric input_tokens for an API token.
        clean = {key: redact(value, self.secrets) for key, value in clean.items()}
        record = {"at": datetime.now(UTC).isoformat(), "kind": redact(kind, self.secrets)[:100], "data": clean}
        with self.path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")

    def chunk(self, chunk: Any) -> None:
        payload = chunk.get("payload") if isinstance(chunk, dict) else getattr(chunk, "payload", None)
        value = payload if isinstance(payload, dict) else {}
        member = getattr(chunk, "source_member", None)
        if member in ROLE_IDS:
            value = {**value, "member_name": member}
        self.write(str(chunk.get("type", "unknown") if isinstance(chunk, dict)
                       else getattr(chunk, "type", "unknown")), value)
