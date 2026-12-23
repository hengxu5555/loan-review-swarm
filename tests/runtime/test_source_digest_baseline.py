"""Reviewed public source digests stay exact file/type/value/line exceptions."""

import json
from hashlib import sha256

from scripts.check_secrets import reviewed_values


def test_public_digest_reason_is_exact_and_not_a_directory_ignore(tmp_path):
    line = 'REVISION = "' + sha256(b"synthetic public archive fixture").hexdigest() + '"'
    entry = {"type": "Hex High Entropy String", "hashed_secret": "a" * 40, "line_number": 1,
             "is_secret": False, "is_verified": False, "reason": "public_source_digest",
             "line_sha256": sha256(line.encode()).hexdigest()}
    (tmp_path / ".secrets.baseline").write_text(json.dumps({"version": "1.5.0", "results": {"fetch.py": [entry]}}))
    assert reviewed_values(tmp_path) == {("fetch.py", entry["type"], entry["hashed_secret"], entry["line_sha256"])}
