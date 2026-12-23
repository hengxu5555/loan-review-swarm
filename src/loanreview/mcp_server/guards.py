"""MCP identity is a trusted transport binding, never a caller-selected role."""

from dataclasses import dataclass

from loanreview.rules import registry

MEMBERS = {"chief_reviewer", "condition_analyst", "completeness_reviewer", "contract_reviewer", "payment_reviewer"}


@dataclass(frozen=True)
class Principal:
    actor: str
    case_id: str
    run_id: str | None = None

    def require(self, case_id: str, actor: str | None = None) -> None:
        if self.actor not in MEMBERS or case_id != self.case_id or (actor is not None and actor != self.actor):
            raise PermissionError("请求身份与服务端绑定的案件/角色不一致")

    def owner(self, check_id: str) -> None:
        spec = registry.all_specs().get(check_id)
        if spec is None or spec.owner_role != self.actor:
            raise PermissionError("此角色不能运行该检查项")

    def leader(self) -> None:
        if self.actor != "chief_reviewer":
            raise PermissionError("此操作仅限主审")
