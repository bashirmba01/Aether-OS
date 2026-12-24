# MBA JINN v10 tests — Receipt Scanner (vision mocked, temp DB).
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import receipts as r


class TestReceipts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = {
            "paths": {"data_dir": os.path.join(self.tmp, "data")},
            "vision": {"provider": "gemini", "gemini_api_key": "k"},
            "expenses": {"currency": "PKR"},
        }

    def test_add_expense(self):
        out = r.add_expense(500, "General Store", "doodh", config=self.cfg)
        self.assertIn("Kharcha likh liya", out)
        self.assertIn("500", out)

    def test_add_bad_amount(self):
        self.assertIn("samajh nahi", r.add_expense("abc", config=self.cfg))
        self.assertIn("0 se zyada", r.add_expense(-5, config=self.cfg))

    def test_report_empty(self):
        self.assertIn("koi kharcha darj nahi", r.expense_report("aaj", self.cfg))

    def test_report_sums(self):
        r.add_expense(500, "A", config=self.cfg)
        r.add_expense(1500, "B", config=self.cfg)
        out = r.expense_report("aaj", self.cfg)
        self.assertIn("2,000", out)

    def test_report_periods(self):
        r.add_expense(100, "A", config=self.cfg)
        self.assertIn("kul Rs 100", r.expense_report("hafta", self.cfg))
        self.assertIn("kul Rs 100", r.expense_report("maheena", self.cfg))

    def test_scan_receipt_mocked(self):
        from core import vision as v
        orig = v._ask_vision
        v._ask_vision = lambda prompt, png, cfg, max_tokens=300: (
            '{"vendor": "Al-Madina Store", "date": "2026-09-27", '
            '"amount": 1250, "currency": "PKR", "items": "atta, cheeni"}'
        )
        img = os.path.join(self.tmp, "rc.jpg")
        with open(img, "wb") as fh:
            fh.write(b"fakeimg")
        try:
            out = r.scan_receipt(img, self.cfg)
        finally:
            v._ask_vision = orig
        self.assertIn("scan ho gayi", out)
        self.assertIn("1,250", out)
        self.assertIn("Al-Madina", out)

    def test_scan_no_amount(self):
        from core import vision as v
        orig = v._ask_vision
        v._ask_vision = lambda p, png, c, max_tokens=300: '{"vendor": "x", "amount": 0}'
        img = os.path.join(self.tmp, "rc2.jpg")
        with open(img, "wb") as fh:
            fh.write(b"fakeimg")
        try:
            out = r.scan_receipt(img, self.cfg)
        finally:
            v._ask_vision = orig
        self.assertIn("raqam nahi mili", out)

    def test_scan_missing_file(self):
        out = r.scan_receipt("/nope.jpg", self.cfg)
        self.assertIn("nahi mili", out)

    def test_export_csv(self):
        r.add_expense(500, "A", "note1", config=self.cfg)
        path = os.path.join(self.tmp, "out", "exp.csv")
        out = r.export_expenses_csv(path, self.cfg)
        self.assertIn("export ho gaya", out)
        with open(path, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("date,vendor,amount,currency,items,note,source", content)
        self.assertIn("500", content)

    def test_export_empty(self):
        out = r.export_expenses_csv(os.path.join(self.tmp, "e.csv"), self.cfg)
        self.assertIn("Koi kharcha darj nahi", out)


if __name__ == "__main__":
    unittest.main()
