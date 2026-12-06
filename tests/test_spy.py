import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

spy = load("ecom-spy", "spy")

SF = os.path.join(FIX, "ecom-spy")
TODAY = datetime.date(2026, 12, 6)
BASE = "https://www.deathwishcoffee.com"
EXAMPLE = os.path.join(ROOT, "ecom-spy", "lumora-home.example.html")
TEARDOWN_KEYS = {"store", "url", "fetched", "offers", "announcement", "pixels", "apps", "price_points", "ads",
                 "hooks", "channels", "summary", "text_sample"}


def fx(name):
    with open(os.path.join(SF, name), "rb") as fh:
        return fh.read()


def example():
    with open(EXAMPLE, "rb") as fh:
        return fh.read()


class FakeNet(object):
    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, url, headers=None):
        self.calls.append(url)
        a = self.answers.get(url, spy.HttpError(404))
        if isinstance(a, Exception):
            raise a
        return a


class Base(unittest.TestCase):
    def setUp(self):
        self.real, self.pause = spy.http_get, spy.PAUSE
        spy.PAUSE = 0
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        spy.http_get, spy.PAUSE = self.real, self.pause
        shutil.rmtree(self.tmp)

    def use(self, answers):
        fake = FakeNet(answers)
        spy.http_get = fake
        return fake

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = spy.main(list(argv) + ["--dir", self.tmp, "--today", "2026-12-06"])
        return code, out.getvalue(), err.getvalue()


class RealHomepage(Base):
    """A real Shopify homepage fetched 2026-12-06 (see fixtures/ecom-spy/ABOUT.txt)."""

    def setUp(self):
        Base.setUp(self)
        self.page = spy.parse_page(fx("home.html"), BASE)

    def test_platform_and_announcement_bar(self):
        self.assertFalse(self.page["blocked"])
        self.assertEqual(self.page["platform"], "shopify")
        self.assertEqual(self.page["announcement"], "12 DAYS OF DEATH WISH - YOUR NEXT ORDER COULD BE FREE | "
                                                    "START A SUBSCRIPTION + GET A FREE WELCOME KIT ($50 VALUE)")

    def test_pixels_from_scripts_and_the_shopify_pixel_list(self):
        for p in ("Meta Pixel", "TikTok Pixel", "Google tag", "Microsoft Advertising UET", "Microsoft Clarity",
                  "Criteo", "AdRoll"):
            self.assertIn(p, self.page["pixels"], p)
        for p in ("PostHog", "Hotjar", "Snap Pixel"):
            self.assertNotIn(p, self.page["pixels"], p)

    def test_apps_by_script_signature(self):
        self.assertEqual(self.page["apps"], ["Klaviyo (email, SMS)", "Ordergroove (subscriptions)",
                                             "Smile.io (loyalty)", "Gorgias (support chat)", "Shop Pay"])

    def test_offers_in_the_visible_text(self):
        got = set((o["type"], o["value"]) for o in self.page["offers"])
        for want in (("percent_off", 15), ("percent_off", 30), ("percent_off", 20), ("spend_threshold", 75.0),
                     ("subscribe", True), ("bundle", True), ("free_gift", True)):
            self.assertIn(want, got)
        self.assertNotIn("buy_x_get_y", [o["type"] for o in self.page["offers"]])

    def test_price_points_are_the_standalone_prices(self):
        self.assertEqual(self.page["price_points"], [13.99, 14.99, 15.99, 19.99, 30.0, 35.0, 38.0, 45.0])
        self.assertNotIn(50.0, self.page["price_points"])      # "($50 VALUE)" is not a price point
        self.assertNotIn(75.0, self.page["price_points"])

    def test_text_sample_is_visible_phrases_only(self):
        ts = self.page["text_sample"]
        self.assertGreater(len(ts), 10)
        self.assertIn("SUBSCRIBE AND SAVE 30% OFF YOUR ORDER", ts)
        for t in ts:
            self.assertGreaterEqual(len(t.split()), 5, t)
            self.assertNotIn("webPixelsConfigList", t)
            self.assertNotIn("function(", t)


class Parsing(Base):
    def test_offer_shapes(self):
        offers = spy.find_offers(["Buy 2, Get 1 Free", "Free shipping on orders over $50",
                                  "Buy one get one 50% off", "FREE SHIPPING", "Spend $75 and save"])
        got = [(o["type"], o["value"]) for o in offers]
        self.assertIn(("buy_x_get_y", "buy 2 get 1 free"), got)
        self.assertIn(("free_shipping_over", 50.0), got)
        self.assertIn(("buy_x_get_y", "buy 1 get 1 50% off"), got)
        self.assertIn(("free_shipping", True), got)
        self.assertIn(("spend_threshold", 75.0), got)
        # a threshold line does not also count as plain free shipping
        self.assertEqual([t for t, v in got].count("free_shipping"), 1)

    def test_a_challenge_page_is_a_block(self):
        self.assertTrue(spy.parse_page(fx("challenge.html"), BASE)["blocked"])
        with self.assertRaises(spy.SpyError):
            spy.run_fetch(self.tmp, BASE, fx("challenge.html"), "", TODAY)

    def test_shopify_pixel_list_parses(self):
        names = spy.shopify_pixel_names(fx("home.html").decode("utf-8"))
        self.assertTrue(any("tiktok" in n for n in names))
        self.assertTrue(any("facebook_pixel" in n for n in names))
        self.assertEqual(spy.shopify_pixel_names("<html>no list</html>"), [])

    def test_slugs(self):
        self.assertEqual(spy.slug_for("https://www.deathwishcoffee.com/"), "deathwishcoffee")
        self.assertEqual(spy.slug_for("https://lumora.example", "Lumora"), "lumora")


class Fetch(Base):
    def test_robots_then_the_homepage_then_the_cache(self):
        net = self.use({BASE + "/robots.txt": b"User-agent: *\nDisallow: /checkout\n", BASE + "/": fx("home.html")})
        body, note = spy.fetch_home(BASE, os.path.join(self.tmp, "cache"))
        self.assertEqual(net.calls, [BASE + "/robots.txt", BASE + "/"])
        body2, note2 = spy.fetch_home(BASE, os.path.join(self.tmp, "cache"))
        self.assertEqual((len(net.calls), body2 == body), (2, True))
        self.assertIn("cache", note2)

    def test_a_429_stops_with_a_way_forward(self):
        net = self.use({BASE + "/robots.txt": b"", BASE + "/": spy.HttpError(429)})
        with self.assertRaises(spy.SpyError) as cm:
            spy.fetch_home(BASE, os.path.join(self.tmp, "cache"))
        self.assertIn("429", str(cm.exception))
        self.assertIn("parse", str(cm.exception))
        self.assertEqual(len(net.calls), 2)

    def test_robots_disallow_means_no_homepage_request(self):
        net = self.use({BASE + "/robots.txt": b"User-agent: *\nDisallow: /\n"})
        with self.assertRaises(spy.SpyError):
            spy.fetch_home(BASE, os.path.join(self.tmp, "cache"))
        self.assertEqual(net.calls, [BASE + "/robots.txt"])

    def test_a_403_on_robots_txt_stops(self):
        net = self.use({BASE + "/robots.txt": spy.HttpError(403)})
        with self.assertRaises(spy.SpyError):
            spy.fetch_home(BASE, os.path.join(self.tmp, "cache"))
        self.assertEqual(len(net.calls), 1)

    def test_cli_fetch_writes_the_contract_schema(self):
        self.use({BASE + "/robots.txt": b"", BASE + "/": fx("home.html")})
        code, out, _ = self.cli("fetch", BASE)
        self.assertEqual(code, 0)
        with open(os.path.join(self.tmp, "teardown", "deathwishcoffee.json"), encoding="utf-8") as fh:
            td = json.load(fh)
        self.assertTrue(TEARDOWN_KEYS <= set(td))
        self.assertEqual(td["fetched"], "2026-12-06")
        self.assertIn("never reuse", out)


class Ads(Base):
    def test_platform_from_the_link(self):
        a = spy.make_ad("https://library.tiktok.com/ads/detail/?ad_id=1", "POV", "ugc", "2026-11-01")
        self.assertEqual(a["platform"], "tiktok")
        self.assertEqual(spy.make_ad("https://www.facebook.com/ads/library/?id=2", "x", "", "2026-11-01")["platform"],
                         "meta")
        with self.assertRaises(spy.SpyError):
            spy.make_ad("https://ads.example/1", "x", "", "2026-11-01")
        with self.assertRaises(spy.SpyError):
            spy.make_ad("https://library.tiktok.com/ads/3", "x", "", "2026-11-05", last_seen="2026-11-01")
        with self.assertRaises(spy.SpyError):
            spy.make_ad("https://library.tiktok.com/ads/3", "  ", "", "2026-11-05")

    def test_analysis(self):
        ads = [spy.make_ad("https://library.tiktok.com/ads/1", "POV: your room at 6pm", "ugc 9s", "2026-10-11"),
               spy.make_ad("https://library.tiktok.com/ads/2", "pov: your room at 6pm", "ugc 9s", "2026-11-14"),
               spy.make_ad("https://www.facebook.com/ads/library/?id=3", "TikTok made me buy it", "ugc 12s",
                           "2026-11-22", last_seen="2026-12-01"),
               spy.make_ad("https://www.instagram.com/p/4", "the lamp that fixed my bedroom", "carousel", "2026-12-02")]
        a = spy.analyse_ads(ads, TODAY)
        self.assertEqual(a["channels"], {"meta": 50.0, "tiktok": 50.0})
        self.assertEqual((a["hooks"][0]["count"], a["hooks"][0]["days"]), (2, 56))
        self.assertEqual(a["hooks"][1]["hook"], "TikTok made me buy it")       # 9 days beats 4
        self.assertEqual(a["cadence"], {"window_days": 28, "new_ads": 3, "per_week": 0.8, "per_day": 0.11})
        self.assertEqual(a["longest"]["days"], 56)
        self.assertIsNone(spy.analyse_ads(ads[:1], TODAY)["cadence"])

    def test_the_worked_example_end_to_end(self):
        code, out, _ = self.cli("parse", EXAMPLE, "--url", "https://lumora.example", "--store", "Lumora")
        self.assertEqual(code, 0)
        self.assertIn("Offers on the homepage: free shipping over $50.00, buy 2 get 1 free, bundle, 10% off", out)
        self.assertIn("Pixels: Meta Pixel, TikTok Pixel", out)
        L, M = "https://library.tiktok.com/ads/detail/?ad_id=example", "https://www.facebook.com/ads/library/?id=example"
        ads = [(L + "1", "POV: your room at 6pm", "2026-10-11", None), (L + "2", "POV: your room at 6pm", "2026-11-14", None),
               (M + "3", "POV: your room at 6pm", "2026-11-20", None), (L + "4", "TikTok made me buy it", "2026-11-09", None),
               (M + "5", "TikTok made me buy it", "2026-11-22", "2026-12-01"),
               (L + "6", "my girlfriend's favorite gift", "2026-11-25", None),
               (M + "7", "my girlfriend's favorite gift", "2026-11-28", None),
               (L + "8", "the lamp that fixed my bedroom", "2026-12-02", None)]
        for link, hook, first, last in ads:
            argv = ["add-ad", "lumora", "--link", link, "--hook", hook, "--first-seen", first]
            if last:
                argv += ["--last-seen", last]
            self.assertEqual(self.cli(*argv)[0], 0)
        code, out, _ = self.cli("report", "lumora")
        self.assertIn("channel share tiktok 62.5%, meta 37.5%", out)
        self.assertIn("Cadence: 7 new ads in the last 28 days (1.8 a week)", out)
        self.assertIn("Longest running: \"POV: your room at 6pm\", 56 days", out)
        # a duplicate link is refused, and a re-read of the homepage keeps the ads
        code, _, err = self.cli("add-ad", "lumora", "--link", L + "1", "--hook", "x", "--first-seen", "2026-11-01")
        self.assertEqual(code, 1)
        self.cli("parse", EXAMPLE, "--url", "https://lumora.example", "--store", "Lumora")
        with open(os.path.join(self.tmp, "teardown", "lumora.json"), encoding="utf-8") as fh:
            td = json.load(fh)
        self.assertEqual((len(td["ads"]), td["hooks"][0], td["channels"]["tiktok"]), (8, "POV: your room at 6pm", 62.5))

    def test_report_needs_a_teardown(self):
        code, _, err = self.cli("report", "nobody")
        self.assertEqual(code, 1)
        self.assertIn("fetch", err)


if __name__ == "__main__":
    unittest.main()
