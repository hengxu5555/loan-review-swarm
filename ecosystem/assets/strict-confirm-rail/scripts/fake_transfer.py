"""Offline fake-transfer demonstration; no money, network, or model."""

import asyncio
import json
import threading
from decimal import Decimal
from types import SimpleNamespace

from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
from openjiuwen.harness.rails.interrupt.interrupt_base import ApproveResult, InterruptResult
from strict_confirm import ConfirmationLedger, Scope, StrictConfirmRail


async def demo():
    balance, version = Decimal("100.00"), 1
    resource_lock = threading.RLock()
    ledger = ConfirmationLedger()
    scope = Scope("synthetic-session", "synthetic-transfer", "operator")
    rail = StrictConfirmRail(ledger, scope, ["fake_transfer"], lambda: str(version))
    args = {"amount": "1.00", "recipient": "SYNTHETIC-NOBODY"}
    call = ToolCall(id="transfer-1", type="function", name="fake_transfer", arguments=json.dumps(args))
    assert isinstance(
        await rail.resolve_interrupt(SimpleNamespace(), call, None, {"fake_transfer": True}), InterruptResult
    )
    # Test-only trusted human fixture. Never put this approval in a model prompt.
    assert isinstance(await rail.resolve_interrupt(SimpleNamespace(), call, {"approved": True}), ApproveResult)
    nonce = rail.take_nonce(call.id)
    with resource_lock:
        assert ledger.consume(nonce, scope, "fake_transfer", args, str(version))
        balance -= Decimal(args["amount"])
        version += 1
    assert not ledger.consume(nonce, scope, "fake_transfer", args, "1")
    return {
        "profile": "synthetic_fake_transfer",
        "model_calls": 0,
        "real_transfers": 0,
        "balance": str(balance),
        "replay_rejected": True,
        "human": "scripted_fixture",
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(demo()), ensure_ascii=False))
