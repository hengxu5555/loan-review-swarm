from pathlib import Path

import pytest

from loanreview.config import Settings
from loanreview.ingest.loader import load_case_bundle
from loanreview.store.repository import Repository


@pytest.fixture
def repository(tmp_path: Path) -> Repository:
    repo = Repository(
        Settings(
            db_url=f"sqlite:///{tmp_path}/review.db",
            var_dir=tmp_path,
            data_dir=Path("data"),
            entrusted_payment_threshold="500000",
        )
    )
    repo.import_case(load_case_bundle("data/dev/dev-001"), Path("data/dev/dev-001").resolve())
    return repo


@pytest.fixture(scope="session", autouse=True)
def ensure_development_materials():
    if not Path("data/dev/dev-001/docs").is_dir():
        from datagen.generate import generate

        generate(out="data", splits=("dev",))
