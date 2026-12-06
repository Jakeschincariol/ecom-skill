import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from _load import load, ROOT, FIX

cl = load("ecom-copy", "copy_lint")
FX = os.path.join(FIX, "ecom-copy")
CFG = os.path.join(ROOT, "ecom-books", "config.example.json")
TODAY = datetime.date(2026, 12, 6)


def product():
    with open(os.path.join(FX, "product.json")) as fh:
        return json.load(fh)


def rules(findings, severity="ERROR"):
    return sorted(set(f["rule"] for f in findings if f["severity"] == severity))


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cl.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Claims(unittest.TestCase):
    def test_the_viral_page_copy_fails_on_every_count(self):
        with open(os.path.join(FX, "bad.md")) as fh:
            text = fh.read()
        f = cl.lint_text(text, product(), "text", TODAY, ["Lumora", "lumora.co"])
        self.assertEqual(rules(f), ["cert", "health", "love", "only-left", "other-store", "review-count", "safety",
                                    "sold", "stars", "urgency", "was"])
        cats = set(x["category"] for x in f)
        for c in ("scarcity", "urgency", "reviews", "sold", "was price", "health", "safety", "borrowed"):
            self.assertIn(c, cats)

    def test_every_error_cites_its_source(self):
        f = cl.lint_text("Only 2 left! Rated 4.9 stars. Was $89. Cures insomnia.", {}, "t", TODAY)
        for x in f:
            self.assertTrue(x["source"].startswith("https://"), x)
        srcs = set(x["source"] for x in f)
        self.assertIn(cl.SRC["dark"], srcs)
        self.assertIn(cl.SRC["reviews"], srcs)
        self.assertIn(cl.SRC["pricing"], srcs)
        self.assertIn(cl.SRC["health"], srcs)

    def test_real_stock_makes_only_n_left_true(self):
        p = {"evidence": {"stock": 3}}
        self.assertEqual(rules(cl.lint_text("Only 3 left", p, "t", TODAY)), [])
        self.assertEqual(rules(cl.lint_text("Only 2 left", p, "t", TODAY)), ["only-left"])

    def test_a_real_sale_end_date(self):
        p = {"evidence": {"sale_ends": "2026-12-31"}}
        self.assertEqual(rules(cl.lint_text("Sale ends tonight", p, "t", TODAY)), [])
        p = {"evidence": {"sale_ends": "2026-12-01"}}
        self.assertEqual(rules(cl.lint_text("Sale ends tonight", p, "t", TODAY)), ["urgency"])

    def test_review_numbers_must_match_real_reviews(self):
        p = {"reviews": [{"rating": 5, "text": "Lovely"}, {"rating": 4, "text": "Good"}]}
        self.assertEqual(rules(cl.lint_text("Rated 4.5 stars from 2 reviews", p, "t", TODAY)), [])
        f = cl.lint_text("Rated 4.9 stars from 18,240 reviews", p, "t", TODAY)
        self.assertEqual(rules(f), ["review-count", "stars"])
        self.assertTrue(any("real average is 4.5" in x["fix"] for x in f))

    def test_units_sold_needs_the_real_total(self):
        self.assertEqual(rules(cl.lint_text("286 sold", {"evidence": {"units_sold": 286}}, "t", TODAY)), [])
        self.assertEqual(rules(cl.lint_text("212k+ sold", {"evidence": {"units_sold": 286}}, "t", TODAY)), ["sold"])

    def test_was_price_only_after_ecom_price_passed_it(self):
        self.assertEqual(rules(cl.lint_text("Was $89, now $49", {}, "t", TODAY)), ["was"])
        ok = {"compare_at_check": {"show": True}}
        self.assertEqual(rules(cl.lint_text("Was $89, now $49", ok, "t", TODAY)), [])

    def test_cert_marks_need_the_certificate(self):
        self.assertEqual(rules(cl.lint_text("FCC certified", {"certs": ["FCC"]}, "t", TODAY)), [])
        self.assertEqual(rules(cl.lint_text("UL listed", {"certs": ["FCC"]}, "t", TODAY)), ["cert"])
        # lower-case words that happen to spell a mark are not marks
        self.assertEqual(rules(cl.lint_text("ce n'est pas ul", {}, "t", TODAY)), [])

    def test_health_claims_stay_errors_without_evidence(self):
        f = cl.lint_text("Helps you sleep better and relieves stress", {}, "t", TODAY)
        self.assertEqual(rules(f), ["health"])
        self.assertEqual(len(f), 2)

    def test_plain_product_facts_pass(self):
        p = product()
        res = cl.lint_copy(p, TODAY)
        self.assertEqual(res["errors"], 0, res["findings"])


class Reading(unittest.TestCase):
    def test_grade_is_low_for_plain_words_and_high_for_jargon(self):
        plain = "Put it on a shelf. Aim it at a wall. Switch it on. You get a warm glow."
        hard = ("Utilizing proprietary photonic diffusion methodologies, this luminaire facilitates "
                "extraordinarily immersive atmospheric transformations throughout residential environments.")
        self.assertLess(cl.grade(plain), 4)
        self.assertGreater(cl.grade(hard), 14)
        self.assertIsNone(cl.grade("Too short."))

    def test_length_and_grade_warnings(self):
        p = {"copy": {"headline": "x" * 70, "bullets": ["one"],
                      "description": ("Utilizing proprietary photonic diffusion methodologies, this luminaire "
                                      "facilitates extraordinarily immersive atmospheric transformations.")}}
        res = cl.lint_copy(p, TODAY)
        msgs = " ".join(f["message"] for f in res["findings"])
        self.assertIn("headline is 70 characters", msgs)
        self.assertIn("1 bullets", msgs)
        self.assertIn("reading grade", msgs)
        self.assertEqual(res["errors"], 0)


class Outline(unittest.TestCase):
    def test_outline_uses_only_facts_from_the_files(self):
        with open(CFG) as fh:
            cfg = json.load(fh)
        o = cl.outline(product(), cfg)
        self.assertEqual(o["facts"]["price"], "$49.00")
        self.assertEqual(o["facts"]["shipping"], "Ships within 5 days. Then 7-12 days in transit.")
        self.assertEqual(o["facts"]["bundle"], "Buy 2, get 1 free")
        self.assertIn("30 days", o["copy"]["faq"][1]["a"])
        self.assertEqual(o["facts"]["returns"], "30-day returns.")
        # the skeleton itself passes the claims lint
        self.assertEqual(rules(cl.lint_text(json.dumps(o["copy"]), {}, "t", TODAY)), [])

    def test_merge_never_overwrites(self):
        p = {"copy": {"headline": "Mine"}}
        copy, added = cl.merge_outline(p, {"headline": "TODO", "subhead": "TODO"})
        self.assertEqual(copy["headline"], "Mine")
        self.assertEqual(added, ["subhead"])


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copytree(os.path.join(FX, "teardown"), os.path.join(self.tmp, "teardown"))
        shutil.copy(os.path.join(FX, "product.json"), self.tmp)
        shutil.copy(os.path.join(FX, "config.json"), self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_lint_file_exits_two_and_names_the_studied_store(self):
        code, out, _ = run("--dir", self.tmp, "--today", "2026-12-06", "lint", "--file", os.path.join(FX, "bad.md"))
        self.assertEqual(code, 2)
        self.assertIn("another store's name", out)
        self.assertIn("FAIL", out)

    def test_lint_product_copy_passes(self):
        code, out, _ = run("--dir", self.tmp, "--today", "2026-12-06", "lint")
        self.assertEqual(code, 0, out)

    def test_outline_write_fills_only_empty_keys(self):
        path = os.path.join(self.tmp, "product.json")
        with open(path) as fh:
            p = json.load(fh)
        p["copy"] = {"headline": "My own headline"}
        with open(path, "w") as fh:
            json.dump(p, fh)
        code, out, _ = run("--dir", self.tmp, "outline", "--write")
        self.assertEqual(code, 0)
        with open(path) as fh:
            p = json.load(fh)
        self.assertEqual(p["copy"]["headline"], "My own headline")
        self.assertIn("faq", p["copy"])


if __name__ == "__main__":
    unittest.main()
