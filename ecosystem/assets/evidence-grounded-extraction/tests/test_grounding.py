import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from grounding import check


class GroundingTests(unittest.TestCase):
    def test_reject_then_correct_from_same_original(self):
        specs = {"id": {"type": "text"}}
        lines = {"D1:L1.1": {"doc_id": "D1", "page": 1, "text": "编号：SYN-001"}}
        value = {"key": "id", "value": "SYN-002", "refs": ["D1:L1.1"]}
        self.assertFalse(check(specs, lines, value)["ok"])
        self.assertTrue(check(specs, lines, {**value, "value": "SYN-001"})["ok"])
        self.assertFalse(check(specs, lines, {**value, "value": "SYN-001", "refs": []})["ok"])
        self.assertTrue(check(specs, lines, {"key": "id", "value": None, "note": "原文缺失"})["ok"])


if __name__ == "__main__":
    unittest.main()
