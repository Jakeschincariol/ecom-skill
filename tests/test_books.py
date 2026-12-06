import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

books = load("ecom-books", "books")

CONFIG = os.path.join(ROOT, "ecom-books", "config.example.json")
LEDGER = os.path.join(FIX, "ecom-books", "ledger.csv")


def cfg(**budget):
    with open(CONFIG, encoding="utf-8") as fh:
        c = json.load(fh)
    c["budget"].update(budget)
    return c


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = books.main(argv)
    return code, out.getvalue(), err.getvalue()


class Config(unittest.TestCase):
    def test_missing_file_gives_the_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            c = books.load_config(d)
        self.assertEqual(c["budget"]["monthly_cap"], 500)
        self.assertEqual(c["pricing"]["payment_fee_pct"], 2.9)
        self.assertIn("budget.monthly_cap", c["_defaults_used"])

    def test_the_example_config_needs_no_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(CONFIG, os.path.join(d, "config.json"))
            c = books.load_config(d)
        self.assertEqual(c["_defaults_used"], [])
        self.assertEqual(c["growth"]["win_probability"], 0.95)        # other sections pass through

    def test_bad_json_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "config.json"), "w") as fh:
                fh.write("{nope")
            with self.assertRaises(books.BooksError):
                books.load_config(d)


class Ledger(unittest.TestCase):
    def test_reads_rows_and_the_folder(self):
        rows = books.read_ledger(LEDGER)
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[3]["type"], "sale")
        self.assertEqual(rows[3]["amount"], 49.0)
        self.assertEqual(len(books.read_ledger(os.path.dirname(LEDGER))), 12)
        self.assertEqual(books.read_ledger("/nonexistent/ledger.csv"), [])

    def test_rows_are_validated(self):
        books.validate_row({"date": "2026-12-01", "type": "sale", "amount": 49})
        for bad in ({"date": "2026-12-01", "type": "gift", "amount": 5},
                    {"date": "2026-12-01", "type": "sale", "amount": -49},
                    {"date": "12/01", "type": "sale", "amount": 49}):
            with self.assertRaises(books.BooksError):
                books.validate_row(bad)


class Fees(unittest.TestCase):
    def test_stripe_standard_rate(self):
        self.assertEqual(books.card_fee(49, cfg()), 1.72)        # 2.9% + $0.30
        self.assertEqual(books.card_fee(98, cfg()), 3.14)
        self.assertEqual(books.card_fee(49, {}), 1.72)           # the default is the same rate


class CheckSpend(unittest.TestCase):
    def test_month_spend_counts_money_put_in(self):
        rows = books.read_ledger(LEDGER)
        self.assertEqual(books.month_spend(rows, "2026-12-06"), 173.40)   # ads 120 + cogs 53.40
        self.assertEqual(books.month_spend(rows, "2026-11-30"), 47.50)    # sample + app

    def test_pass_and_block(self):
        rows = books.read_ledger(LEDGER)
        ok = books.check_spend(cfg(), rows, 60, "2026-12-06")
        self.assertEqual(ok["verdict"], "PASS")
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["remaining_after"], 266.60)
        no = books.check_spend(cfg(), rows, 400, "2026-12-06")
        self.assertEqual(no["verdict"], "BLOCK")
        self.assertIn("monthly cap", no["reasons"][0])
        self.assertEqual(books.check_spend(cfg(), rows, 400, "2027-01-02")["verdict"], "PASS")

    def test_the_cap_is_inclusive_and_takes_a_path(self):
        rows = books.read_ledger(LEDGER)
        self.assertTrue(books.check_spend(cfg(), rows, 326.60, "2026-12-06")["ok"])
        self.assertFalse(books.check_spend(cfg(monthly_cap=100), LEDGER, 1, "2026-12-06")["ok"])

    def test_bad_amounts_block(self):
        for bad in (0, -5, None, "lots"):
            self.assertEqual(books.check_spend(cfg(), [], bad, "2026-12-06")["verdict"], "BLOCK", bad)


class Pnl(unittest.TestCase):
    def test_december(self):
        dec = books.pnl(cfg(), books.read_ledger(LEDGER), "2026-12")[0]
        self.assertEqual(dec["orders"], 4)
        self.assertEqual(dec["revenue"], 196.0)          # 245 sales - 49 refund
        self.assertEqual(dec["fees"], 8.30)              # estimated: 3 x 1.72 + 3.14
        self.assertTrue(dec["fees_estimated"])
        self.assertEqual(dec["gross_profit"], 134.30)
        self.assertEqual(dec["profit"], 14.30)
        self.assertEqual(dec["margin_pct"], 7.3)

    def test_real_fee_rows_replace_the_estimate(self):
        rows = books.read_ledger(LEDGER) + [{"date": "2026-12-05", "type": "fee", "amount": 9.10}]
        dec = books.pnl(cfg(), rows, "2026-12")[0]
        self.assertEqual(dec["fees"], 9.10)
        self.assertFalse(dec["fees_estimated"])

    def test_months_without_sales(self):
        nov = books.pnl(cfg(), books.read_ledger(LEDGER), "2026-11")[0]
        self.assertEqual(nov["profit"], -47.50)
        self.assertIsNone(nov["margin_pct"])

    def test_per_order(self):
        res = books.per_order(cfg(), books.read_ledger(LEDGER))
        self.assertEqual(res["orders"], 4)
        self.assertEqual(res["revenue"], 49.0)
        self.assertEqual(res["contribution"], 33.57)
        self.assertEqual(res["profit"], -8.30)
        self.assertEqual(res["roas"], 1.63)
        self.assertEqual(res["break_even_roas"], 1.46)
        self.assertEqual(books.per_order(cfg(), [])["orders"], 0)


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        shutil.copy(CONFIG, os.path.join(self.d, "config.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_writes_the_contract_header(self):
        code, out, _ = run(["add", "sale", "--dir", self.d, "--ref", "1001", "--amount", "49", "--date", "2026-12-01"])
        self.assertEqual(code, 0)
        with open(os.path.join(self.d, "ledger.csv"), encoding="utf-8") as fh:
            self.assertEqual(fh.readline().strip(), "date,type,ref,amount,note")
            self.assertEqual(fh.readline().strip(), "2026-12-01,sale,1001,49.00,")

    def test_add_warns_over_the_cap(self):
        run(["add", "ads", "--dir", self.d, "--amount", "450", "--date", "2026-12-01"])
        code, out, _ = run(["add", "ads", "--dir", self.d, "--amount", "100", "--date", "2026-12-02"])
        self.assertIn("WARNING: this month is over your $500.00 cap", out)

    def test_check_exit_codes_and_empty_books(self):
        code, out, _ = run(["check", "--dir", self.d, "--amount", "60", "--today", "2026-12-06"])
        self.assertEqual(code, 0)
        self.assertIn("nothing is paid until you say yes", out)
        code, _, _ = run(["check", "--dir", self.d, "--amount", "600", "--today", "2026-12-06"])
        self.assertEqual(code, 1)
        code, out, _ = run(["pnl", "--dir", self.d])
        self.assertIn("No ledger rows yet", out)

    def test_pnl_text(self):
        shutil.copy(LEDGER, os.path.join(self.d, "ledger.csv"))
        code, out, _ = run(["pnl", "--dir", self.d, "--month", "2026-12"])
        self.assertIn("payment fees    -$8.30  (estimate: 2.9% + $0.30 per sale)", out)
        self.assertIn("profit           $14.30  (7.3% of revenue)", out)
        self.assertIn("Not financial or tax advice", out)


if __name__ == "__main__":
    unittest.main()
