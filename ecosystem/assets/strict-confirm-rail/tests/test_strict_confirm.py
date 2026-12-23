import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fake_transfer import demo
from strict_confirm import ConfirmationLedger, Scope


class ConfirmTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_sdk_fake_transfer(self):
        self.assertTrue((await demo())["replay_rejected"])

    def test_concurrent_single_consume(self):
        ledger = ConfirmationLedger()
        scope = Scope("session", "resource", "reviewer")
        nonce = ledger.issue(scope, "fake_transfer", {"amount": "1.00"}, "v1", "call")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(
                pool.map(lambda _: ledger.consume(nonce, scope, "fake_transfer", {"amount": "1.00"}, "v1"), range(16))
            )
        self.assertEqual(sum(results), 1)

    def test_tampering_cross_session_and_stale_resource(self):
        ledger = ConfirmationLedger()
        scope = Scope("session", "resource", "reviewer")
        nonce = ledger.issue(scope, "fake_transfer", {"amount": "1.00"}, "v1", "call")
        self.assertFalse(
            ledger.consume(nonce, Scope("other", "resource", "reviewer"), "fake_transfer", {"amount": "1.00"}, "v1")
        )
        self.assertFalse(ledger.consume(nonce, scope, "fake_transfer", {"amount": "2.00"}, "v1"))
        self.assertFalse(ledger.consume(nonce, scope, "fake_transfer", {"amount": "1.00"}, "v2"))
        self.assertTrue(ledger.consume(nonce, scope, "fake_transfer", {"amount": "1.00"}, "v1"))


if __name__ == "__main__":
    unittest.main()
