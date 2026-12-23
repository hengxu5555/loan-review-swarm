"""Policy activation validation. Persistence lives in the repository layer."""

from loanreview.schemas import CheckSpec, FindingStatus, Policy

from .evaluator import validate_regex
from .paths import allowed_paths


def validate_activation(policy: Policy, spec: CheckSpec) -> None:
    if policy.check_id != spec.check_id:
        raise ValueError("policy and check IDs differ")
    if policy.effect == FindingStatus.PASS and not spec.policy_eligible:
        raise ValueError("this check cannot be relaxed by policy")
    predicates = policy.when.all + policy.when.any
    if len(predicates) < 2:
        raise ValueError("a policy requires at least two constrained predicates")
    for predicate in predicates:
        if predicate.path not in allowed_paths():
            raise ValueError(f"unsupported fact path: {predicate.path}")
        if predicate.op == "regex":
            if not isinstance(predicate.value, str):
                raise ValueError("regex requires a string")
            validate_regex(predicate.value)
    if policy.effect != FindingStatus.FAIL:
        # A disjunction cannot guarantee that both compared sides are constrained.
        if policy.when.any:
            raise ValueError("relaxing policies must constrain both sides with all predicates")
        paths = {p.path for p in policy.when.all if p.op not in {"exists", "not_exists", "ne", "not_in"}}
        sides = {p.split(".")[0] for p in paths}
        if len(sides) < 2:
            raise ValueError("relaxing policies must constrain both compared sides")
        required: dict[str, set[str]] = {
            "C-USE-001": {"approval", "loan_contracts[*]", "drawdown"},
            "C-USE-002": {"invoices[*]", "trade_contracts[*]", "loan_contracts[*]"},
            "C-USE-005": {"payee_license", "trade_contracts[*]"},
        }
        if policy.check_id in required and not required[policy.check_id] <= sides:
            raise ValueError("policy omits a compared business object")
        compared_fields: dict[str, set[str]] = {
            "C-USE-001": {"approval.purpose.value", "loan_contracts[*].purpose.value", "drawdown.purpose.value"},
            "C-USE-002": {
                "invoices[*].items[*].name.value",
                "trade_contracts[*].subject.value",
                "loan_contracts[*].purpose.value",
            },
            "C-USE-005": {"payee_license.business_scope.value", "trade_contracts[*].subject.value"},
        }
        if policy.check_id in compared_fields and not compared_fields[policy.check_id] <= paths:
            raise ValueError("policy omits a compared fact value")
