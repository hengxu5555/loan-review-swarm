import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from conditions import candidates, validate_coverage


class ConditionsTests(unittest.TestCase):
    def test_preserve_cross_page_composite(self):
        lines = [
            {"ref": "D01:L1.1", "text": "放款条件："},
            {"ref": "D01:L1.2", "text": "1. 放款前须提供决议并办妥抵押登记，"},
            {"ref": "D01:L2.1", "text": "且由经办人复核后方可提款。"},
        ]
        values = candidates(lines)
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0]["refs"], ["D01:L1.2", "D01:L2.1"])
        self.assertTrue(validate_coverage(values, lines)["requires_full_review"])

    def test_empty_requires_reading_whole_approval(self):
        self.assertFalse(validate_coverage([], [])["covered"])

    def test_split_footer_does_not_change_text_refs_or_confidence(self):
        lines = [
            {"ref": "D01:L1.1", "text": "放款前提条件：放款前提供股东会决议", "confidence": 0.8},
            {"ref": "D01:L1.2", "text": "示例银行/所有主体和号码均为虚构"},
            {"ref": "D01:L1.3", "text": "1/1", "confidence": 0.3},
        ]
        expected = [
            {"text": "放款前提供股东会决议", "refs": ["D01:L1.1"], "requires_review": True, "confidence": 0.8}
        ]
        self.assertEqual(candidates(lines), expected)
        self.assertTrue(validate_coverage(expected, lines)["covered"])

    def test_similar_prefix_must_not_hide_an_obligation(self):
        for text in (
            "示例银行/所有主体和号码均为虚构，仍须核对合同。",
            "第 1 页附表须随批复一并核验。",
            "模拟数据 · 仅供测试，仍须核对签署人。",
            "模拟数据需在放款前核对，材料仅供测试",
        ):
            with self.subTest(text=text):
                lines = [{"ref": "D01:L1.1", "text": text}]
                self.assertEqual([item["text"] for item in candidates(lines)], [text])

    def test_cross_page_continuation_ignores_footer_and_retains_other_fractions(self):
        lines = [
            {"ref": "D01:L1.1", "text": "放款条件：提款比例不得超过"},
            {"ref": "D01:L1.2", "text": "示例银行 / 全部主体与号码均为虚构 / 数字 PDF 测试样本"},
            {"ref": "D01:L1.3", "text": "| 1 / 2"},
            {"ref": "D01:L2.1", "text": "2/3"},
            {"ref": "D01:L2.2", "text": "，且须复核。", "confidence": 0.6},
            {"ref": "D01:L2.3", "text": "2/2"},
        ]
        result = candidates(lines)
        self.assertEqual([item["text"] for item in result], ["提款比例不得超过2/3，且须复核。", "2/2"])
        self.assertEqual(result[0]["refs"], ["D01:L1.1", "D01:L2.1", "D01:L2.2"])
        self.assertEqual(result[0]["confidence"], 0.6)

    def test_ambiguous_page_counts_remain_visible(self):
        first = {"ref": "D01:L1.1", "text": "放款条件：应核对比例"}
        footer = {"ref": "D01:L1.2", "text": "示例银行/所有主体和号码均为虚构"}
        for tail in (
            [{"ref": "D01:L1.3", "text": "1/2"}],
            [{"ref": "D01:L1.3", "text": "2/1"}],
            [{"ref": "D01:L1.3", "text": "1/1"}, {"ref": "D01:L1.4", "text": "的材料。"}],
            [{"ref": "D01:L2.1", "text": "2/2"}],
            [{"ref": "D01:L1.3", "text": "1/1，须复核。"}],
        ):
            with self.subTest(tail=tail):
                result = candidates([first, footer, *tail])
                self.assertIn(tail[0]["ref"], result[0]["refs"])

    def test_same_line_footer_and_multiple_documents_have_separate_counts(self):
        lines = [
            {"ref": "D01:L1.1", "text": "放款条件：须提交证明"},
            {"ref": "D01:L1.2", "text": "示例银行 / 所有主体和号码均为虚构 | 1 / 2"},
            {"ref": "D01:L2.1", "text": "且须核对日期。"},
            {"ref": "D02:L1.1", "text": "放款条件：须提交决议"},
            {"ref": "D02:L1.2", "text": "示例银行 / 所有主体和号码均为虚构"},
            {"ref": "D02:L1.3", "text": "1/1"},
        ]
        self.assertEqual(
            [item["refs"] for item in candidates(lines)], [["D01:L1.1", "D01:L2.1"], ["D02:L1.1"]]
        )

    def test_another_fraction_after_a_complete_footer_is_not_a_split_page_count(self):
        lines = [
            {"ref": "D01:L1.1", "text": "放款条件：提款比例为"},
            {"ref": "D01:L1.2", "text": "示例银行 / 所有主体和号码均为虚构 | 1 / 1"},
            {"ref": "D01:L1.3", "text": "1/1"},
        ]
        self.assertEqual(candidates(lines)[0]["refs"], ["D01:L1.1", "D01:L1.3"])

    def test_empty_or_missing_pages_cannot_confirm_a_number(self):
        lines = [
            {"ref": "D01:L1.1", "text": "放款条件：提款比例为"},
            {"ref": "D01:L1.2", "text": "示例银行 / 所有主体和号码均为虚构"},
            {"ref": "D01:L1.3", "text": "1/3"},
            {"ref": "D01:L3.1", "text": "且须复核。"},
        ]
        self.assertIn("D01:L1.3", candidates(lines)[0]["refs"])

    def test_tampering_with_text_or_refs_is_rejected(self):
        lines = [{"ref": "D01:L1.1", "text": "放款前须提交股东会决议。"}]
        original = candidates(lines)[0]
        for change in ({"text": "已落实。"}, {"refs": ["D02:L1.1"]}):
            self.assertFalse(validate_coverage([{**original, **change}], lines)["covered"])

    def test_footers_cannot_bypass_input_validation(self):
        footer = {"ref": "D01:L1.1", "text": "示例银行/所有主体和号码均为虚构"}
        for extra in (footer, {}, {"text": "1/1", "ref": "bad"}):
            with self.assertRaises(ValueError):
                candidates([footer, extra])


if __name__ == "__main__":
    unittest.main()
