import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from amount_date import add_months, amounts_match, parse_amount, term_dates


class AmountDateTests(unittest.TestCase):
    def test_decimal_and_consistency(self):
        self.assertEqual(parse_amount("人民币壹亿贰仟叁佰万元零伍分"), Decimal("123000000.05"))
        self.assertTrue(amounts_match("123.05", "壹佰贰拾叁元零伍分"))
        self.assertFalse(amounts_match("123.00", "壹佰贰拾叁元零伍分"))

    def test_invalid_values_are_not_rounded_or_guessed(self):
        for value in (
            "",
            "NaN",
            "1.001",
            "1,00",
            "壹佰贰元",
            "壹万贰元",
            "壹壹元",
            "壹元贰角叁角",
            "壹元垃圾",
            "壹元整伍分",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_amount(value)

    def test_leap_and_month_end(self):
        self.assertEqual(add_months(date(2024, 1, 31), 1), date(2024, 2, 29))
        self.assertTrue(term_dates("2024-02-29", "2025-02-28", 12)["matches"])
        with self.assertRaises(ValueError):
            term_dates("2024-02-30", "2025-02-28", 12)


if __name__ == "__main__":
    unittest.main()
