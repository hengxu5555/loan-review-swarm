"""检查项注册表。

每个确定性检查项是一个纯函数 `(CaseFacts) -> list[Finding]`，用 @register_check 注册。
禁止在本包内调用 LLM、网络或数据库；需要语义判断的检查项放在 loanreview.semantic。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from loanreview.schemas import CaseFacts, CheckKind, CheckSpec, Finding

CheckFn = Callable[[CaseFacts], list[Finding]]


@dataclass(frozen=True)
class RegisteredCheck:
    spec: CheckSpec
    fn: CheckFn | None  # semantic/visual 检查项在本包只登记元数据，fn 为 None


_REGISTRY: dict[str, RegisteredCheck] = {}


def register_check(spec: CheckSpec) -> Callable[[CheckFn], CheckFn]:
    if spec.kind != CheckKind.DETERMINISTIC:
        raise ValueError(f"{spec.check_id}: only deterministic checks may register a function here")

    def deco(fn: CheckFn) -> CheckFn:
        if spec.check_id in _REGISTRY:
            raise ValueError(f"duplicate check_id {spec.check_id}")
        _REGISTRY[spec.check_id] = RegisteredCheck(spec=spec, fn=fn)
        return fn

    return deco


def register_spec_only(spec: CheckSpec) -> None:
    """登记 semantic/visual 检查项的元数据，实现位于 loanreview.semantic。"""
    if spec.check_id in _REGISTRY:
        raise ValueError(f"duplicate check_id {spec.check_id}")
    _REGISTRY[spec.check_id] = RegisteredCheck(spec=spec, fn=None)


def all_specs() -> dict[str, CheckSpec]:
    return {k: v.spec for k, v in sorted(_REGISTRY.items())}


def get(check_id: str) -> RegisteredCheck:
    return _REGISTRY[check_id]


def deterministic_checks(owner_role: str | None = None) -> list[RegisteredCheck]:
    return [
        rc
        for rc in _REGISTRY.values()
        if rc.fn is not None and (owner_role is None or rc.spec.owner_role == owner_role)
    ]
