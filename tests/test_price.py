import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from _load import load, ROOT, FIX

price = load("ecom-price", "price")
FX = os.path.join(FIX, "ecom-price")
CFG = os.path.join(ROOT, "ecom-books", "config.example.json")
D = datetime.date


def settings():
    with open(CFG) as fh:
        return price.settings(json.load(fh))


def product():
    with open(os.path.join(FX, "product.json")) as fh:
        return json.load(fh)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = price.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Margin(unittest.TestCase):
    def test_the_worked_example(self):
        # example data: $49 lamp, $6.80 unit + $2.10 shipping, Stripe 2.9% + $0.30
        m = price.margin(49.0, 6.80, 2.10, settings())
        self.assertEqual(m["landed"], 8.90)
        self.assertEqual(m["fee"], 1.72)
        self.assertEqual(m["profit"], 38.38)
        self.assertEqual(m["margin_pct"], 78.3)
        self.assertEqual(m["break_even_roas"], 1.28)
        self.assertEqual(m["max_cpa"], 38.38)
        self.assertEqual(m["target_cpa"], 8.98)
        self.assertEqual(m["target_roas"], 5.46)

    def test_fee_defaults_to_the_stripe_rate_when_config_is_empty(self):
        s = price.settings({})
        self.assertEqual((s["payment_fee_pct"], s["payment_fee_fixed"]), (2.9, 0.30))
        self.assertEqual(price.fee(100.0, s), 3.20)
        self.assertEqual(price.fee(0, s), 0.0)

    def test_fee_rounds_half_up_to_the_cent(self):
        s = dict(settings(), payment_fee_pct=2.5, payment_fee_fixed=0.0)
        self.assertEqual(price.fee(0.5, s), 0.01)  # 0.0125 -> 0.01
        self.assertEqual(price.fee(1.0, s), 0.03)  # 0.025 -> 0.03, not banker's 0.02

    def test_a_price_that_loses_money(self):
        m = price.margin(9.0, 6.80, 2.10, settings())
        self.assertTrue(m["loses_money"])
        self.assertIsNone(m["break_even_roas"])
        self.assertEqual(m["max_cpa"], 0.0)

    def test_no_cost_is_an_error_not_a_guess(self):
        with self.assertRaises(price.PriceError):
            price.margin(49.0, None, 0, settings())


class Suggest(unittest.TestCase):
    def test_charm_prices_end_in_nine(self):
        self.assertEqual(price.charm(24.80), 29.0)
        self.assertEqual(price.charm(29.0), 29.0)
        self.assertEqual(price.charm(52.0), 59.0)
        self.assertEqual(price.charm(4.20), 4.99)
        self.assertEqual(price.charm(5.99), 5.99)

    def test_floor_price_for_the_target_margin(self):
        r = price.suggest(6.80, 2.10, settings())
        self.assertEqual(r["floor"], 24.80)
        self.assertEqual(r["suggested"], 29.0)
        self.assertGreaterEqual(r["at_suggested"]["margin_pct"], 60.0)

    def test_price_band_note(self):
        s = dict(settings(), price_band=[20.0, 25.0])
        r = price.suggest(6.80, 2.10, s)
        self.assertTrue(any("over your price band" in n for n in r["notes"]))

    def test_impossible_target(self):
        s = dict(settings(), target_margin_pct=98)
        with self.assertRaises(price.PriceError):
            price.suggest(6.80, 2.10, s)


class Bundles(unittest.TestCase):
    def test_buy_two_get_one(self):
        b = price.bundle(49.0, 6.80, 2.10, 2, 1, settings())
        self.assertEqual((b["units"], b["charge"], b["fee"], b["profit"]), (3, 98.0, 3.14, 68.16))
        self.assertEqual(b["per_unit"], 32.67)
        self.assertEqual(b["discount_pct"], 33.3)
        self.assertEqual(b["flags"], [])
        self.assertEqual(b["vs_single"], 29.78)  # more per order than one unit, less per unit

    def test_a_bundle_that_loses_money_is_flagged(self):
        b = price.bundle(12.0, 6.80, 2.10, 1, 1, settings())
        self.assertTrue(b["flags"][0].startswith("LOSES MONEY"))

    def test_tiers(self):
        rows = price.tiers(49.0, 6.80, 2.10, settings())
        self.assertEqual([r["units"] for r in rows], [1, 2, 3, 3])
        self.assertEqual(rows[0]["profit"], 38.38)


class CompareAt(unittest.TestCase):
    def test_a_competitors_price_is_not_your_former_price(self):
        r = price.compare_at_check(product(), settings(), D(2026, 12, 6))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertFalse(r["show"])
        self.assertIn("233.1", r["source"])

    def test_passes_after_a_real_period_at_that_price(self):
        p = dict(product(), price_history=[{"price": 89, "from": "2026-09-01", "to": "2026-11-15"},
                                           {"price": 49, "from": "2026-11-16"}])
        r = price.compare_at_check(p, settings(), D(2026, 12, 6))
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["days"], 76)

    def test_too_short_or_too_long_ago(self):
        short = dict(product(), price_history=[{"price": 89, "from": "2026-11-01", "to": "2026-11-10"}])
        self.assertEqual(price.compare_at_check(short, settings(), D(2026, 12, 6))["verdict"], "FAIL")
        old = dict(product(), price_history=[{"price": 89, "from": "2026-01-01", "to": "2026-03-31"}])
        r = price.compare_at_check(old, settings(), D(2026, 12, 6))
        self.assertEqual(r["verdict"], "FAIL")
        self.assertTrue(any("more than 90 days ago" in x for x in r["reasons"]))

    def test_compare_at_not_above_price(self):
        r = price.compare_at_check({"price": 49, "compare_at": 45}, settings(), D(2026, 12, 6))
        self.assertEqual(r["verdict"], "FAIL")

    def test_no_compare_at(self):
        self.assertEqual(price.compare_at_check({"price": 49}, settings(), D(2026, 12, 6))["verdict"], "NONE")


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for f in ("product.json", "config.json"):
            shutil.copy(os.path.join(FX, f), self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_all_write_fills_product_json(self):
        code, out, _ = run("--dir", self.tmp, "--today", "2026-12-06", "all", "--write")
        self.assertEqual(code, 0)
        self.assertIn("$38.38", out)
        self.assertIn("FAIL, do not show it", out)
        with open(os.path.join(self.tmp, "product.json")) as fh:
            p = json.load(fh)
        self.assertEqual(p["bundle"]["label"], "Buy 2, get 1 free")
        self.assertEqual(p["bundle"]["price"], 98.0)
        self.assertFalse(p["compare_at_check"]["show"])

    def test_compare_exits_two_on_fail(self):
        code, _, _ = run("--dir", self.tmp, "--today", "2026-12-06", "compare")
        self.assertEqual(code, 2)

    def test_json_margin(self):
        code, out, _ = run("--dir", self.tmp, "--json", "margin", "--price", "59")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["price"], 59.0)


if __name__ == "__main__":
    unittest.main()
