import copy
import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

source = load("ecom-source", "source")

SF = os.path.join(FIX, "ecom-source")
TODAY = datetime.date(2026, 12, 6)


def example():
    with open(os.path.join(ROOT, "ecom-source", "suppliers.example.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    for k in ("picked", "sample", "checks"):
        data.setdefault(k, {} if k != "picked" else "")
    return data


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copy(os.path.join(SF, "config.json"), os.path.join(self.tmp, "config.json"))
        self.cfg = source.load_config(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = source.main(list(argv) + ["--dir", self.tmp, "--today", "2026-12-06"])
        return code, out.getvalue(), err.getvalue()

    def write(self, name, obj):
        with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as fh:
            json.dump(obj, fh)


class Money(Base):
    def test_the_worked_example_numbers(self):
        q = example()["quotes"][0]
        e = source.economics(q, 49.0, self.cfg)
        self.assertEqual((e["landed"], e["fee"], e["gross_per_unit"], e["profit_per_unit"], e["margin_pct"]),
                         (8.90, 1.72, 40.10, 38.38, 78.3))
        self.assertTrue(e["meets_target"])
        self.assertEqual(e["max_unit_cost_for_target"], 15.78)    # 49 x 0.4 - 1.72 - 2.10
        self.assertEqual(e["cash_to_start"], 445.0)

    def test_fees_come_from_config_with_defaults(self):
        cfg = source.load_config(tempfile.mkdtemp())
        self.assertEqual((cfg["pricing"]["payment_fee_pct"], cfg["pricing"]["payment_fee_fixed"]), (2.9, 0.30))
        self.assertEqual(cfg["store"]["markets"], ["US"])
        cfg["pricing"]["payment_fee_pct"] = 3.5
        self.assertEqual(source.card_fee(100, cfg), 3.80)

    def test_ranking_puts_a_stop_last_even_when_cheapest(self):
        data = example()
        flags, _, _ = source.check_quotes(data, self.cfg, store_names=["Lumora"])
        rows = source.compare(data, 49.0, self.cfg, flags)
        self.assertEqual([(r["id"], r["stop"]) for r in rows], [("Q1", False), ("Q2", False), ("Q3", True)])
        self.assertEqual(data["quotes"][2]["margin_pct"], 81.0)

    def test_a_quote_needs_sane_numbers(self):
        for bad in ((0, 1, 1, 1), (5, -1, 1, 1), (5, 1, 0, 1), (5, 1, 1, -1)):
            with self.assertRaises(source.SourceError):
                source.make_quote("S", "https://s.example", *bad)
        with self.assertRaises(source.SourceError):
            source.make_quote("S", "not a url", 5, 1, 1, 1)
        q = source.make_quote("S", "https://s.example", 5, 1, 10, 3, certs=["ul", "Fcc", "rohs"])
        self.assertEqual(q["certs"], ["FCC", "RoHS", "UL/ETL"])


class Checks(Base):
    def test_counterfeit_signs_and_trademarks_stop(self):
        for title in ("Sunset lamp 1:1 replica", "Stanley style tumbler 40oz", "Disney princess night light",
                      "Pokemon card sleeve", "designer bag AAA quality", "inspired by a viral lamp"):
            levels = [f["level"] for f in source.ip_flags(title)]
            self.assertIn("stop", levels, title)

    def test_compatibility_wording_is_a_check_not_a_stop(self):
        f = source.ip_flags("Magnetic phone stand for iPhone 15")
        self.assertEqual([x["level"] for x in f], ["check"])
        self.assertEqual(source.ip_flags("USB sunset projection lamp, 16 colours, remote"), [])
        self.assertEqual(source.ip_flags("Apple slicer and corer"), [])      # a fruit, not the brand

    def test_the_viral_store_name_and_the_avoid_list_stop(self):
        f = source.ip_flags("Lumora style sunset lamp", avoid=["kids toys"], store_names=["Lumora"])
        self.assertEqual([x["kind"] for x in f], ["viral-store-name"])
        f = source.ip_flags("Kids toy robot", avoid=["kids toys"])
        self.assertEqual([x["kind"] for x in f], ["avoid"])

    def test_viral_names_come_from_viral_json_and_teardowns(self):
        self.write("viral.json", {"candidates": [{"store": "Lumora"}, {"store": "AB"}]})
        os.makedirs(os.path.join(self.tmp, "teardown"))
        self.write(os.path.join("teardown", "pawsy.json"), {"store": "Pawsy"})
        self.assertEqual(source.viral_names(self.tmp), ["Lumora", "Pawsy"])

    def test_categories(self):
        self.assertEqual(source.categories_for("Sunset Lamp"), ["electrical"])
        self.assertEqual(source.categories_for("Kids night light"), ["electrical", "children"])
        self.assertEqual(source.categories_for("Portable power bank"), ["electrical", "battery"])
        self.assertEqual(source.categories_for("Ceramic coffee mug"), ["food-contact"])
        self.assertEqual(source.categories_for("Cloud slides"), [])

    def test_safety_marks_per_market_each_with_a_source(self):
        data = example()
        flags, cats, markets = source.check_quotes(data, self.cfg, markets=["US", "EU"], store_names=["Lumora"])
        self.assertEqual((cats, markets), (["electrical"], ["US", "EU"]))
        q1 = flags["Q1"]
        asks = sorted(f["mark"] for f in q1 if f["level"] == "check")
        listed = sorted(f["mark"] for f in q1 if f["level"] == "info")
        self.assertEqual(asks, ["EU-RP", "UL/ETL"])
        self.assertEqual(listed, ["CE", "FCC", "RoHS"])
        for fl in flags.values():
            for f in fl:
                if f["kind"] == "safety-mark":
                    self.assertTrue(f["source"].startswith("https://"), f)
        self.assertEqual(sorted(f["kind"] for f in flags["Q3"] if f["level"] == "stop"),
                         ["counterfeit", "counterfeit", "viral-store-name"])

    def test_us_only_by_default_and_batteries_everywhere(self):
        data = {"product": "Rechargeable lamp", "quotes": [source.make_quote("S", "https://s.example", 5, 1, 1, 1,
                                                                             qid="Q1")]}
        flags, cats, markets = source.check_quotes(data, self.cfg)
        self.assertEqual(markets, ["US"])
        self.assertEqual(sorted(f["mark"] for f in flags["Q1"]), ["FCC", "UL/ETL", "UN38.3"])

    def test_cli_check_exits_1_on_a_stop(self):
        self.write("suppliers.json", example())
        self.write("viral.json", {"candidates": [{"store": "Lumora"}]})
        code, out, _ = self.cli("check", "--market", "US", "--market", "EU")
        self.assertEqual(code, 1)
        self.assertIn("Q3 Sunpeak Electronics  STOP", out)
        self.assertIn("Not legal advice", out)


class PickAndSample(Base):
    def setUp(self):
        Base.setUp(self)
        self.data = example()
        shutil.copy(os.path.join(SF, "ledger.csv"), os.path.join(self.tmp, "ledger.csv"))
        self.flags, _, _ = source.check_quotes(self.data, self.cfg, store_names=["Lumora"])

    def test_pick_writes_product_json_and_keeps_the_rest(self):
        self.write("product.json", {"name": "", "copy": {"headline": "kept"}, "price": None})
        q, prod = source.pick(self.data, self.tmp, "q1", self.cfg, price=49)
        self.assertEqual(self.data["picked"], "Q1")
        self.assertEqual((prod["name"], prod["brand"], prod["cost"], prod["price"]),
                         ("Goldhour Sunset Lamp", "Goldhour", 8.9, 49.0))
        self.assertEqual(prod["copy"], {"headline": "kept"})
        self.assertEqual(prod["images"], [])

    def test_a_sample_is_only_a_proposal_until_a_clear_yes(self):
        s = source.propose_sample(self.data, self.tmp, "Q1", 1, None, self.cfg, TODAY, self.flags)
        self.assertEqual((s["status"], s["total"], s["yes_line"]), ("proposed", 8.9, "yes, order 1 sample for $8.90"))
        self.assertEqual(s["budget"]["spent_this_month"], 480.0)          # the real ecom-books check_spend
        with self.assertRaises(source.SourceError):
            source.record_yes(self.data, "sure, go ahead", "2026-12-06T10:00:00")
        self.assertEqual(self.data["sample"]["status"], "proposed")
        s, why = source.record_yes(self.data, "yes, order 1 sample for $8.90", "2026-12-06T10:01:00")
        self.assertEqual((s["status"], s["yes_text"], s["yes_at"]),
                         ("approved", "yes, order 1 sample for $8.90", "2026-12-06T10:01:00"))
        with self.assertRaises(source.SourceError):
            source.record_yes(self.data, "yes", "2026-12-06T10:02:00")    # nothing waiting any more

    def test_what_counts_as_a_yes(self):
        s = {"qty": 1, "total": 8.9, "product": "Sunset Lamp", "supplier": "B"}
        for ok in ("yes", "Yes.", "yes, order 1 sample for $8.90", "yep, 8.90 is fine"):
            self.assertTrue(source.parse_yes(ok, s)[0], ok)
        for bad in ("", "ok", "sure", "go", "do it", "yes?", "yes but cheaper", "yes, order 2", "yes to all of them",
                    "yes if it ships today", "yes for $9.50", "no"):
            self.assertFalse(source.parse_yes(bad, s)[0], bad)

    def test_a_stop_quote_gets_no_sample(self):
        with self.assertRaises(source.SourceError) as cm:
            source.propose_sample(self.data, self.tmp, "Q3", 1, None, self.cfg, TODAY, self.flags)
        self.assertIn("replica", str(cm.exception))

    def test_the_sample_cap(self):
        with self.assertRaises(source.SourceError) as cm:
            source.propose_sample(self.data, self.tmp, "Q1", 1, 75, self.cfg, TODAY, self.flags)
        self.assertIn("sample cap", str(cm.exception))

    def test_the_monthly_cap_through_ecom_books(self):
        with self.assertRaises(source.SourceError) as cm:      # 480 spent + 25 > 500
            source.propose_sample(self.data, self.tmp, "Q1", 1, 25, self.cfg, TODAY, self.flags)
        self.assertIn("budget check blocked", str(cm.exception))

    def test_a_new_proposal_clears_the_old_yes(self):
        source.propose_sample(self.data, self.tmp, "Q1", 1, None, self.cfg, TODAY, self.flags)
        source.record_yes(self.data, "yes", "2026-12-06T10:00:00")
        s = source.propose_sample(self.data, self.tmp, "Q2", 1, None, self.cfg, TODAY, self.flags)
        self.assertEqual((s["status"], s["yes_text"], s["quote"]), ("proposed", "", "Q2"))

    def test_without_ecom_books_it_stops(self):
        alone = os.path.join(self.tmp, "repo", "ecom-source")
        os.makedirs(alone)
        shutil.copy(os.path.join(ROOT, "ecom-source", "source.py"), alone)
        import importlib.util
        spec = importlib.util.spec_from_file_location("ecom_source_alone", os.path.join(alone, "source.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with self.assertRaises(mod.SourceError) as cm:
            mod.load_books()
        self.assertIn("run /ecom-books", str(cm.exception))

    def test_a_stubbed_budget_answer_is_respected(self):
        class Books(object):
            @staticmethod
            def check_spend(config, ledger, amount, today):
                return {"ok": False, "reasons": ["monthly cap: stub says no"]}
        with self.assertRaises(source.SourceError) as cm:
            source.propose_sample(self.data, self.tmp, "Q1", 1, None, self.cfg, TODAY, self.flags, books=Books)
        self.assertIn("stub says no", str(cm.exception))

    def test_the_cli_flow_records_the_yes_word_for_word(self):
        self.write("suppliers.json", example())
        self.write("viral.json", {"candidates": [{"store": "Lumora"}]})
        code, out, _ = self.cli("compare", "--price", "49")
        self.assertIn("Best: Q1 Brightway Lighting Co: $8.90 landed, $40.10 per unit before the card fee, "
                      "$38.38 after it (78.3%), meets the target.", out)
        self.assertEqual(self.cli("pick", "Q1", "--price", "49")[0], 0)
        code, out, _ = self.cli("sample", "propose")
        self.assertEqual(code, 0)
        self.assertIn("this month spent $480.00 of $500.00, $11.10 left after this", out)
        code, _, err = self.cli("sample", "yes", "--text", "sure, go ahead")
        self.assertEqual(code, 1)
        code, out, _ = self.cli("sample", "yes", "--text", "yes, order 1 sample for $8.90")
        self.assertEqual(code, 0)
        with open(os.path.join(self.tmp, "suppliers.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual((saved["sample"]["status"], saved["sample"]["yes_text"]),
                         ("approved", "yes, order 1 sample for $8.90"))
        self.assertIn("books.py add sample --ref Q1 --amount 8.90", out)


if __name__ == "__main__":
    unittest.main()
