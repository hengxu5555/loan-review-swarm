import argparse
from pathlib import Path

from loguru import logger

from loanreview.config import settings
from loanreview.ingest.loader import load_case_bundle
from loanreview.pipeline.orchestrator import run_case
from loanreview.store.repository import Repository


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    args = parser.parse_args()
    repo = Repository(settings)
    if args.case not in {case.case_id for case in repo.list_cases()}:
        source = settings.data_dir / ("evolution" if args.case.startswith("evolution") else "dev") / args.case
        repo.import_case(load_case_bundle(source), source.resolve())
    run_case(repo, args.case)
    report = repo.report(args.case)
    output = Path("var/reports") / f"{args.case}.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report.markdown)
    logger.info("Opinion {}: {}", report.verdict.value, output.resolve())


if __name__ == "__main__":
    main()
