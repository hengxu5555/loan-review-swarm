"""One durable budget shared by SDK agents, the tool judge and optional VLM."""

import threading

from sqlmodel import Session

from loanreview.store.models import RunRow
from loanreview.store.repository import Repository
from loanreview.swarm.control import RunControl


class BudgetCheckpoint:
    def __init__(self, repo: Repository, run_id: str, control: RunControl):
        self.repo, self.run_id, self.control = repo, run_id, control
        self.lock = threading.RLock()

    def __call__(self) -> None:
        with self.lock:
            control = self.control
            incoming = control.tokens_in - control.reported_in
            outgoing = control.tokens_out - control.reported_out
            if incoming or outgoing:
                # record_swarm_usage commits before reporting an exceeded cap.
                control.reported_in, control.reported_out = control.tokens_in, control.tokens_out
                try:
                    self.repo.record_swarm_usage(self.run_id, incoming, outgoing)
                except ValueError:
                    control.fail("模型总用量达到运行预算")
            with Session(self.repo.engine) as session:
                run = session.get(RunRow, self.run_id)
                control.shared_tokens_used = run.tokens_in + run.tokens_out if run is not None else control.budget
                if run is not None and run.status not in {"running", "completed"}:
                    control.fail("服务端已停止运行，禁止继续调用模型")
                if run is None or run.tokens_in + run.tokens_out >= control.budget:
                    control.fail("模型总用量达到运行预算")

    def totals(self) -> tuple[int, int]:
        with self.lock, Session(self.repo.engine) as session:
            run = session.get(RunRow, self.run_id)
            return ((run.tokens_in if run else 0) + self.control.tokens_in - self.control.reported_in,
                    (run.tokens_out if run else 0) + self.control.tokens_out - self.control.reported_out)
