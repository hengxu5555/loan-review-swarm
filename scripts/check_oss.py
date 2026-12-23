"""Check packaging evidence without certifying ownership or legal permissions."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(root: Path = ROOT) -> dict:
    required = ["LICENSE", "NOTICE", "THIRD_PARTY.md", "uv.lock", "deploy/oss/provenance.json"]
    missing = [name for name in required if not (root / name).is_file()]
    license_ok = (root / "LICENSE").is_file() and "Apache License" in (root / "LICENSE").read_text()
    return {
        "ok": not missing and license_ok,
        "missing": missing,
        "apache_license_present": license_ok,
        "scope": "交付文件存在性和许可证文本标记；不证明权利归属、公司许可或参赛比例",
        "manual_checks": ["逐项补齐未知发行包许可", "作者与公司授权", "第三方代码归属复核", "README章节复核"],
    }


def main() -> int:
    result = check()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
