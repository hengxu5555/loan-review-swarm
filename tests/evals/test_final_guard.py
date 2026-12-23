"""Only temporary synthetic directories; never open the project's sealed corpus."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier

import pytest

from evals.final import FinalGuardError, main, reserve_attempt
from loanreview.config import ModelEndpoint
from loanreview.config import Settings as ServiceSettings
from loanreview.harness.settings import Settings as RuntimeSettings


def configuration():
    alias = {
        "provider": "OpenAI", "api_base": "https://synthetic.invalid/v1", "api_key": "synthetic-key", "model": "mock",
    }
    return {
        "confirmed": True, "reviewer": "合成审核员", "revision": "source-sha256:" + "a" * 64,
        "runtime": RuntimeSettings(_env_file=None, LR_MODEL_MAIN=alias, LR_MODEL_READER=alias),
        "service": ServiceSettings(_env_file=None, llm_enabled=True,
                                   lr_model_judge=ModelEndpoint(**alias), lr_model_vlm=ModelEndpoint(**alias)),
        "now": datetime(2026, 12, 19, tzinfo=UTC),
    }


@pytest.mark.parametrize(
    "invalid", ["confirm", "reviewer", "revision", "date", "disabled", "main", "reader", "judge", "vlm",
                "budget", "timeout"]
)
def test_ineligible_attempt_does_not_open_any_directory(tmp_path: Path, monkeypatch, invalid):
    args = configuration()
    if invalid == "confirm":
        args["confirmed"] = False
    elif invalid == "reviewer":
        args["reviewer"] = " "
    elif invalid == "revision":
        args["revision"] = "unknown"
    elif invalid == "date":
        args["now"] = datetime(2026, 12, 18, 15, 59, tzinfo=UTC)
    elif invalid == "disabled":
        args["service"].llm_enabled = False
    elif invalid == "budget":
        args["runtime"].token_budget = 0
    elif invalid == "timeout":
        args["runtime"].case_timeout_s = 901
    elif invalid in {"main", "reader"}:
        getattr(args["runtime"], invalid).model = ""
    else:
        setattr(args["service"], "lr_model_" + invalid, None)

    def forbidden(*_, **__):
        raise AssertionError("ineligible guard must not access filesystem")

    monkeypatch.setattr(os, "open", forbidden)
    with pytest.raises(FinalGuardError):
        reserve_attempt(tmp_path / "not-created", **args)


def test_only_one_concurrent_attempt_and_no_secrets_in_marker(tmp_path: Path):
    barrier = Barrier(6)

    def attempt(_):
        barrier.wait()
        try:
            return reserve_attempt(tmp_path, **configuration())
        except FinalGuardError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=6) as workers:
        results = list(workers.map(attempt, range(6)))
    assert sum(result == "already_opened" for result in results) == 5
    marker = (tmp_path / ".opened").read_text()
    assert "synthetic-key" not in marker and "synthetic.invalid" not in marker
    assert json.loads(marker)["automatic_retry_allowed"] is False
    assert (tmp_path / ".opened").stat().st_mode & 0o777 == 0o600
    with pytest.raises(FinalGuardError, match="重试"):
        reserve_attempt(tmp_path, **configuration())


def test_marker_survives_write_failure_without_retry(tmp_path: Path, monkeypatch):
    def broken(*_, **__):
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(json, "dump", broken)
    with pytest.raises(OSError, match="disk failure"):
        reserve_attempt(tmp_path, **configuration())
    assert (tmp_path / ".opened").exists()
    with pytest.raises(FinalGuardError, match="重试"):
        reserve_attempt(tmp_path, **configuration())


def test_cli_does_not_touch_data_or_consume_attempt(tmp_path: Path, monkeypatch, capsys):
    def forbidden(*_, **__):
        raise AssertionError("inactive CLI must not access filesystem")

    monkeypatch.setattr(os, "open", forbidden)
    assert main(["--i-know-this-is-final", "--reviewer", "合成审核员"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "not_run"
    assert result["final_runner_connected"] is True
    assert result["marker_created"] is result["sealed_data_accessed"] is False


def test_execute_before_freeze_never_reads_configuration_or_files(monkeypatch, capsys):
    from evals import final

    monkeypatch.setattr(final, "utc_now", lambda: datetime(2026, 11, 4, tzinfo=UTC))

    def forbidden(*_, **__):
        raise AssertionError("premature CLI must not read files or model configuration")

    monkeypatch.setattr(os, "open", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "resolve", forbidden)
    assert main(["--execute", "--i-know-this-is-final", "--reviewer", "合成审核员"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "before_freeze"
    assert result["marker_created"] is result["sealed_data_accessed"] is False
