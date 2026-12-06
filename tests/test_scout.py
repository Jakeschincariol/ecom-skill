import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

scout = load("ecom-scout", "scout")

SF = os.path.join(FIX, "ecom-scout")
TODAY = datetime.date(2026, 12, 6)
BASE = "https://www.deathwishcoffee.com"
NICHE = {"keywords": [], "price_band": [20.0, 80.0], "avoid": ["supplements", "skincare claims", "kids toys"]}


def fx(name):
    with open(os.path.join(SF, name), "rb") as fh:
        return fh.read()


class FakeNet(object):
    """Stands in for http_get: url -> bytes, or an exception to raise. Records every call."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, url, headers=None):
        self.calls.append(url)
        a = self.answers.get(url, scout.HttpError(404))
        if isinstance(a, Exception):
            raise a
        return a


class Base(unittest.TestCase):
    def setUp(self):
        self.real = scout.http_get
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        scout.http_get = self.real
        shutil.rmtree(self.tmp)

    def use(self, answers):
        fake = FakeNet(answers)
        scout.http_get = fake
        return fake

    def inspect(self, **kw):
        return scout.inspect_store(BASE, TODAY, os.path.join(self.tmp, "cache"), pause=0, **kw)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = scout.main(list(argv) + ["--dir", self.tmp, "--today", "2026-12-06"])
        return code, out.getvalue(), err.getvalue()


def lumora():
    return scout.make_candidate("Lumora", "https://lumora.example", "Sunset Lamp", 41200000,
                                "https://video.example/lumora/sunset-lamp", ad_count=148, first_seen="2026-10-11",
                                price=49, est_revenue=612000, revenue_source="https://estimates.example/lumora")


class Score(Base):
    def test_point_bands(self):
        self.assertEqual([scout.views_points(v) for v in (0, 1, 50000, 250000, 1000000, 10000000)],
                         [0, 3, 8, 15, 22, 30])
        self.assertEqual([scout.age_points(d) for d in (None, -3, 30, 31, 60, 90, 180, 181)],
                         [0, 0, 20, 15, 15, 10, 5, 0])
        self.assertEqual([scout.ads_points(n) for n in (0, 4, 5, 20, 50, 100)], [0, 0, 5, 10, 15, 20])
        self.assertEqual([scout.revenue_points(r) for r in (None, 1, 25000, 100000, 250000)], [0, 4, 8, 12, 15])

    def test_price_band_and_the_25_percent_margin(self):
        band = [20.0, 80.0]
        self.assertEqual(scout.price_points(49, band), 15)
        self.assertEqual(scout.price_points(16, band), 7)     # 20 x 0.75 = 15
        self.assertEqual(scout.price_points(100, band), 7)    # 80 x 1.25 = 100
        self.assertEqual(scout.price_points(101, band), 0)
        self.assertEqual(scout.price_points(None, band), 0)

    def test_the_worked_example_scores_95(self):
        score, why = scout.score_candidate(lumora(), TODAY, NICHE)
        self.assertEqual(score, 95)
        self.assertEqual(why[0], "+30 views 41.2M")
        self.assertEqual(why[1], "+15 first seen 56 days ago")
        self.assertEqual(why[4], "+15 est revenue $612K/mo")

    def test_the_avoid_list_costs_25_and_says_why(self):
        c = scout.make_candidate("Tinytots", "https://tinytots.example", "Kids toy drone", 2000000,
                                 "https://video.example/t", ad_count=30, first_seen="2026-11-20", price=30)
        score, why = scout.score_candidate(c, TODAY, NICHE)
        self.assertEqual(score, 22 + 20 + 10 + 15 - 25)
        self.assertIn("-25 on your avoid list: kids toys", why)

    def test_unknown_revenue_scores_nothing_and_is_listed_to_fill(self):
        c = scout.make_candidate("Nestbloom", "https://nestbloom.example", "Mini waffle maker", 12300000,
                                 "https://video.example/n", ad_count=22, first_seen="2026-06-01", price=24)
        score, why = scout.score_candidate(c, TODAY, NICHE)
        self.assertEqual(score, 55)
        self.assertEqual(scout.missing(c), ["est_monthly_revenue"])

    def test_the_example_file_ranks_like_the_docs(self):
        with open(os.path.join(ROOT, "ecom-scout", "viral.example.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        ranked = scout.score_all(data, TODAY, NICHE)
        self.assertEqual([(c["store"], c["score"]) for c in ranked],
                         [("Lumora", 95), ("Pawsy", 85), ("Frostie", 77), ("Driftly", 72), ("Nestbloom", 55)])


class Candidates(Base):
    def test_evidence_needs_sources(self):
        with self.assertRaises(scout.ScoutError):
            scout.make_candidate("A", "https://a.example", "x", 10, "not a url")
        with self.assertRaises(scout.ScoutError):
            scout.make_candidate("A", "https://a.example", "x", 10, "https://v.example/1", est_revenue=5000)
        with self.assertRaises(scout.ScoutError):
            scout.make_candidate("A", "https://a.example", "x", -1, "https://v.example/1")

    def test_a_duplicate_is_refused_and_replace_keeps_the_catalogue(self):
        data = {"updated": "", "candidates": []}
        scout.add_candidate(data, lumora(), TODAY)
        data["candidates"][0]["catalog"] = {"status": "ok", "products": 3}
        with self.assertRaises(scout.ScoutError):
            scout.add_candidate(data, lumora(), TODAY)
        scout.add_candidate(data, lumora(), TODAY, replace=True)
        self.assertEqual(len(data["candidates"]), 1)
        self.assertEqual(data["candidates"][0]["catalog"]["products"], 3)

    def test_cli_add_then_score_writes_viral_json(self):
        code, out, _ = self.cli("add", "--store", "Lumora", "--url", "https://lumora.example", "--product",
                                "Sunset Lamp", "--views", "41200000", "--views-source", "https://video.example/l",
                                "--ad-count", "148", "--first-seen", "2026-10-11", "--price", "49")
        self.assertEqual(code, 0)
        self.assertIn("still to fill: est_monthly_revenue", out)
        code, out, _ = self.cli("score")
        self.assertEqual(code, 0)
        self.assertIn("Not financial advice", out)
        with open(os.path.join(self.tmp, "viral.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        c = data["candidates"][0]
        self.assertEqual(c["score"], 80)
        self.assertEqual(set(c["evidence"]) >= {"views", "views_source", "ad_count", "est_monthly_revenue",
                                                 "first_seen", "price"}, True)


class Robots(Base):
    def test_the_real_shopify_robots_txt(self):
        rules = scout.parse_robots(fx("robots.txt").decode("utf-8"))
        self.assertTrue(scout.robots_allows(rules, "/products.json"))
        self.assertTrue(scout.robots_allows(rules, "/sitemap.xml"))
        self.assertTrue(scout.robots_allows(rules, "/products/dark-roast"))
        self.assertFalse(scout.robots_allows(rules, "/cart/add"))
        self.assertFalse(scout.robots_allows(rules, "/en-ca/checkouts/abc"))   # /*/checkouts/

    def test_longest_match_wildcards_and_our_own_group(self):
        text = ("User-agent: *\nDisallow: /\n\nUser-agent: ecom-skill\nDisallow: /private\n"
                "Allow: /private/ok$\nDisallow: /*.json$\n")
        rules = scout.parse_robots(text)
        self.assertTrue(scout.robots_allows(rules, "/"))
        self.assertFalse(scout.robots_allows(rules, "/private/x"))
        self.assertTrue(scout.robots_allows(rules, "/private/ok"))
        self.assertFalse(scout.robots_allows(rules, "/products.json"))
        self.assertTrue(scout.robots_allows(rules, "/products.json?page=2"))
        self.assertFalse(scout.robots_allows(scout.parse_robots("User-agent: *\nDisallow: /\n"), "/products.json"))


class Catalogue(Base):
    def test_numbers_from_the_real_products_json(self):
        products = json.loads(fx("products-page1.json").decode("utf-8"))["products"]
        s = scout.summarize_products(products, TODAY)
        self.assertEqual((s["products"], s["variants"]), (8, 16))
        self.assertEqual((s["price_min"], s["price_max"]), (14.99, 119.99))
        self.assertEqual((s["earliest_created"], s["newest_created"]), ("2013-11-04", "2026-11-12"))
        self.assertEqual(s["added_last_90_days"], 4)
        self.assertEqual(s["sold_out"], 1)
        self.assertEqual(s["on_sale_pct"], 25.0)    # a compare-at equal to the price is not a sale
        self.assertEqual(s["newest"][0]["title"], "Triple Threat Chocolate Bark Bundle")

    def test_inspect_reads_robots_then_one_page_and_caches(self):
        net = self.use({BASE + "/robots.txt": fx("robots.txt"),
                        BASE + "/products.json?limit=250&page=1": fx("products-page1.json")})
        r = self.inspect()
        self.assertEqual((r["status"], r["platform"], r["products"], r["requests"]), ("ok", "shopify", 8, 2))
        self.assertEqual(net.calls, [BASE + "/robots.txt", BASE + "/products.json?limit=250&page=1"])
        r2 = self.inspect()
        self.assertEqual((r2["status"], r2["requests"]), ("ok", 0))
        self.assertEqual(len(net.calls), 2)

    def test_a_429_stops_everything(self):
        net = self.use({BASE + "/robots.txt": fx("robots.txt"),
                        BASE + "/products.json?limit=250&page=1": scout.HttpError(429)})
        r = self.inspect()
        self.assertEqual(r["status"], "blocked")
        self.assertIn("429", r["note"])
        self.assertEqual(len(net.calls), 2)          # no sitemap, no retry

    def test_a_403_on_robots_txt_stops_before_the_catalogue(self):
        net = self.use({BASE + "/robots.txt": scout.HttpError(403)})
        r = self.inspect()
        self.assertEqual(r["status"], "blocked")
        self.assertEqual(net.calls, [BASE + "/robots.txt"])

    def test_no_products_json_falls_back_to_the_sitemap(self):
        sm = "https://www.deathwishcoffee.com/sitemap_products_1.xml?from=171104582&to=15432768290871"
        net = self.use({BASE + "/robots.txt": fx("robots.txt"), BASE + "/sitemap.xml": fx("sitemap.xml"),
                        sm: fx("sitemap_products_1.xml")})
        r = self.inspect()
        self.assertEqual((r["status"], r["sitemap_products"]), ("ok", 6))
        self.assertIn("sitemap only", r["note"])
        self.assertIn(sm, net.calls)

    def test_robots_disallow_means_not_fetched(self):
        net = self.use({BASE + "/robots.txt": b"User-agent: *\nDisallow: /products.json\nDisallow: /sitemap.xml\n"})
        r = self.inspect()
        self.assertEqual(r["status"], "unknown")
        self.assertIn("disallows", r["note"])
        self.assertEqual(net.calls, [BASE + "/robots.txt"])

    def test_pages_stop_at_the_limit(self):
        full = json.dumps({"products": [{"title": "p%d" % i, "created_at": "2026-11-01T00:00:00Z",
                                         "variants": [{"price": "10.00", "available": True}]}
                                        for i in range(250)]}).encode()
        answers = {BASE + "/robots.txt": b""}
        for p in (1, 2, 3):
            answers[BASE + "/products.json?limit=250&page=%d" % p] = full
        net = self.use(answers)
        r = self.inspect(pages=2)
        self.assertEqual((r["products"], r["requests"]), (500, 3))
        self.assertIn("stopped at 2 pages", r["note"])

    def test_inspect_attaches_the_catalogue_to_the_candidate(self):
        data = {"updated": "", "candidates": [scout.make_candidate(
            "DW", BASE, "Members Only Mug", 100000, "https://video.example/m", price=38)]}
        self.use({BASE + "/robots.txt": fx("robots.txt"),
                  BASE + "/products.json?limit=250&page=1": fx("products-page1.json")})
        r = self.inspect()
        self.assertEqual(scout.attach_catalog(data, r), 1)
        cat = data["candidates"][0]["catalog"]
        self.assertEqual((cat["products"], cat["product_created"]), (8, "2026-10-19"))


if __name__ == "__main__":
    unittest.main()
