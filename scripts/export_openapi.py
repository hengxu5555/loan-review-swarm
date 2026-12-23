import json
from pathlib import Path

from loanreview.api.app import app

Path("web/openapi.json").write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding="utf-8")
