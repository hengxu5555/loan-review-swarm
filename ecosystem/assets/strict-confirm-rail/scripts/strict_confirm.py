"""Generic SDK Rail + one-use host ledger. No loanreview dependency.

Only the trusted host may deliver user_input or call issue/take_nonce. The ledger
is process-local: restart invalidates all approvals. Production durable effects
must consume under the same resource lock/transaction as the effect.
"""

import hashlib
import json
import secrets
import threading
from dataclasses import dataclass

from openjiuwen.harness.rails.interrupt.confirm_rail import ConfirmInterruptRail
from openjiuwen.harness.rails.interrupt.interrupt_base import ApproveResult


def arguments(value: str) -> dict:
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("工具参数须为对象")
    digest(parsed)
    return parsed


def digest(value: dict) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Scope:
    session: str
    case: str
    role: str


class ConfirmationLedger:
    def __init__(self):
        self._lock = threading.RLock()
        self._tokens = {}
        self._interactions = set()

    def issue(self, scope, tool, args, snapshot, interaction):
        if not all((scope.session, scope.case, scope.role, tool, snapshot, interaction)):
            raise ValueError("确认绑定不完整")
        with self._lock:
            key = (scope, interaction)
            if key in self._interactions:
                raise ValueError("本次中断已处理")
            nonce = secrets.token_urlsafe(32)
            self._tokens[nonce] = (scope, tool, digest(args), snapshot)
            self._interactions.add(key)
            return nonce

    def consume(self, nonce, scope, tool, args, snapshot):
        with self._lock:
            expected = (scope, tool, digest(args), snapshot)
            if nonce not in self._tokens or self._tokens[nonce] != expected:
                return False
            del self._tokens[nonce]
            return True


class StrictConfirmRail(ConfirmInterruptRail):
    def __init__(self, ledger, scope, tool_names, snapshotter):
        super().__init__(tool_names=tool_names)
        self.ledger, self.scope, self.snapshotter = ledger, scope, snapshotter
        self.allowed = frozenset(tool_names)
        self.prepared, self.pending, self.finished = {}, {}, set()

    def take_nonce(self, interaction):
        return self.pending.pop(interaction, None)

    async def resolve_interrupt(self, ctx, tool_call, user_input, auto_confirm_config=None):
        identifier = getattr(tool_call, "id", None)
        try:
            if not identifier or tool_call.name not in self.allowed or identifier in self.finished:
                raise ValueError("不支持或已处理的中断")
            args = arguments(tool_call.arguments)
            snapshot = self.snapshotter()
            exact = (tool_call.name, digest(args), snapshot)
            if user_input is None:
                if identifier in self.prepared and self.prepared[identifier] != exact:
                    raise ValueError("中断内容已变化")
                self.prepared[identifier] = exact
                return await super().resolve_interrupt(ctx, tool_call, None, auto_confirm_config=None)
            self.finished.add(identifier)
            if (
                not isinstance(user_input, dict)
                or type(user_input.get("approved")) is not bool
                or not user_input["approved"]
                or self.prepared.get(identifier) != exact
            ):
                raise ValueError("须明确人工确认，且参数/资源版本须保持一致")
            decision = await super().resolve_interrupt(ctx, tool_call, {"approved": True}, auto_confirm_config=None)
            if not isinstance(decision, ApproveResult):
                raise ValueError("SDK未批准")
            self.pending[identifier] = self.ledger.issue(self.scope, tool_call.name, args, snapshot, identifier)
            return decision
        except (ValueError, TypeError, AttributeError):
            if identifier:
                self.finished.add(identifier)
            return self.reject(tool_result="一次性确认无效；停止操作并重新请求人工确认")
