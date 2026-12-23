"""Trusted local method-experience review, with explicit reviewer/reason/version."""

import argparse
import json
from pathlib import Path
from typing import Any

from loanreview.config import Settings
from loanreview.store.repository import Repository


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["list", "show", "history", "approve", "reject", "retire", "activate"])
    parser.add_argument("--home", required=True, type=Path)
    parser.add_argument("--id")
    parser.add_argument("--reviewer")
    parser.add_argument("--reason")
    parser.add_argument("--expected-version", type=int)
    args = parser.parse_args()
    database = args.home.expanduser().resolve() / "review.db"
    if not database.is_file():
        parser.error("指定home下没有review.db；不创建空库或猜测全局目录")
    if args.action != "list" and not args.id:
        parser.error("本动作必须提供 --id")
    if args.action in {"approve", "reject", "retire", "activate"} and (
        not args.reviewer or not args.reason or args.expected_version is None
    ):
        parser.error("审批须给出 --reviewer、--reason、--expected-version，禁止自动审批")
    repo = Repository(
        Settings(_env_file=None, db_url=f"sqlite:///{database}", var_dir=database.parent, llm_enabled=False)
    )
    try:
        result: Any
        if args.action == "list":
            result = [item.model_dump(mode="json") for item in repo.skill_experiences()]
        elif args.action == "history":
            result = [item.model_dump(mode="json") for item in repo.skill_experience_history(args.id)]
        elif args.action == "show":
            result = repo.skill_experience(args.id).model_dump(mode="json")
        else:
            result = repo.review_skill_experience(
                args.id, args.action, args.reviewer, args.reason, args.expected_version
            ).model_dump(mode="json")
        print(
            json.dumps(
                {"result": result, "scope": "方法经验审批不改变规则结论；只影响后续新运行快照"},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except (ValueError, KeyError):
        print("操作失败：记录不存在、状态或版本已变化，或审阅信息无效。请先list/show后重试。")
        return 2
    finally:
        repo.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
