import datetime
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from _load import load, FIX

build = load("ecom-build", "build")
FX = os.path.join(FIX, "ecom-build")
TODAY = datetime.date(2026, 12, 6)
LIVE_ONE = "https://buy.stripe.com/5kA3cd0Ab1Xy2Zz000"
LIVE_BUNDLE = "https://buy.stripe.com/9qB4ef1Cd2Yz3Aa001"


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = build.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Store(unittest.TestCase):
    """A copy of the example store (Goldhour, invented) in a temp folder, built once per test."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.d = os.path.join(self.tmp, "store")
        shutil.copytree(FX, self.d)
        code, _, err = run("--dir", self.d, "init", "--tagline", "Golden hour, any hour.")
        self.assertEqual(code, 0, err)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def product(self):
        with open(os.path.join(self.d, "product.json")) as fh:
            return json.load(fh)

    def save(self, p):
        with open(os.path.join(self.d, "product.json"), "w") as fh:
            json.dump(p, fh)

    def render(self):
        return build.render(self.d, today=TODAY)

    def page(self, name="product.html"):
        with open(os.path.join(self.d, "site", name), encoding="utf-8") as fh:
            return fh.read()

    def go_live_links(self):
        p = self.product()
        p["payment_link"], p["bundle"]["payment_link"] = LIVE_ONE, LIVE_BUNDLE
        self.save(p)


class Init(Store):
    def test_brand_json_from_config(self):
        with open(os.path.join(self.d, "brand.json")) as fh:
            b = json.load(fh)
        self.assertEqual((b["name"], b["domain"], b["logo_text"]), ("Goldhour", "goldhour.co", "Goldhour"))
        for k in ("name", "domain", "colors", "fonts", "tagline", "logo_text"):
            self.assertIn(k, b)

    def test_init_refuses_the_studied_stores_name(self):
        code, _, err = run("--dir", self.d, "init", "--name", "Lumora", "--force")
        self.assertEqual(code, 1)
        self.assertIn("pick your own name", err)

    def test_button_text_has_contrast(self):
        self.assertEqual(build.on_color("#B4441B", "#1F1A17"), "#FFFFFF")
        self.assertEqual(build.on_color("#F2C14E", "#1F1A17"), "#1F1A17")
        self.assertGreaterEqual(build.contrast("#B4441B", "#FFFFFF"), 4.5)
        for name, pal in build.PALETTES.items():
            on = build.on_color(pal["accent"], pal["ink"])
            self.assertGreaterEqual(build.contrast(pal["accent"], on), 4.5, name)


class Render(Store):
    def test_writes_every_page(self):
        r = self.render()
        for f in build.SITE_FILES:
            self.assertIn(f, r["files"])
        self.assertEqual(len([f for f in r["files"] if f.startswith("images/")]), 3)

    def test_no_stars_without_real_reviews(self):
        self.render()
        html = self.page()
        self.assertNotIn('class="rating"', html)
        self.assertNotIn('id="reviews"', html)

    def test_stars_from_real_reviews_only(self):
        p = self.product()
        p["reviews"] = [{"name": "Ana", "rating": 5, "text": "Lovely glow.", "verified": True},
                        {"name": "Ben", "rating": 4, "text": "Smaller than I thought."},
                        {"name": "Fake", "rating": 5, "text": ""}]
        self.save(p)
        self.render()
        html = self.page()
        self.assertIn("4.5 &middot; 2 reviews", html)
        self.assertIn("Smaller than I thought.", html)

    def test_fake_was_price_is_hidden(self):
        r = self.render()
        self.assertNotIn("<s>", self.page())
        self.assertTrue(any("HIDDEN" in n for n in r["notes"]))

    def test_honest_was_price_is_shown(self):
        p = self.product()
        p["price_history"] = [{"price": 89, "from": "2026-09-01", "to": "2026-11-15"}, {"price": 49, "from": "2026-11-16"}]
        self.save(p)
        self.render()
        self.assertIn("<s>$89.00</s>", self.page())
        self.assertIn("Save 45%", self.page())

    def test_payment_links_and_bundle(self):
        self.go_live_links()
        self.render()
        html = self.page()
        self.assertIn('href="%s"' % LIVE_ONE, html)
        self.assertIn('data-link="%s"' % LIVE_BUNDLE, html)
        self.assertIn("Best value", html)
        self.assertIn("3 units, $32.67 each", html)
        self.assertNotIn("checkout is not connected", html)

    def test_missing_link_shows_a_preview_warning(self):
        p = self.product()
        p.pop("payment_link")
        self.save(p)
        self.render()
        self.assertIn("checkout is not connected", self.page())

    def test_posthog_snippet_from_config(self):
        self.render()
        html = self.page()
        self.assertIn("posthog.init(\"phc_exampleKeyForTests0000000000000000000000\"", html)
        self.assertIn('api_host: "https://us.i.posthog.com"', html)
        self.assertIn("product_viewed", html)
        self.assertIn("order_completed", self.page("thanks.html"))
        self.assertIn("PostHog", self.page("privacy.html"))
        self.assertEqual(build.api_host("https://eu.posthog.com"), "https://eu.i.posthog.com")
        self.assertEqual(build.api_host("https://e.example.org/"), "https://e.example.org")

    def test_no_posthog_key_no_snippet(self):
        cfg_path = os.path.join(self.d, "config.json")
        with open(cfg_path) as fh:
            cfg = json.load(fh)
        cfg["growth"]["posthog_key"] = ""
        with open(cfg_path, "w") as fh:
            json.dump(cfg, fh)
        self.render()
        self.assertNotIn("posthog.init", self.page())
        self.assertNotIn("i.posthog.com", self.page())
        self.assertIn("does not use analytics", self.page("privacy.html"))

    def test_delivery_promise_and_returns_from_config(self):
        self.render()
        self.assertIn("Ships within 5 days, then 7-12 days to your door", self.page())
        self.assertIn("30-day returns", self.page())
        self.assertIn("hello@goldhour.co", self.page("contact.html"))

    def test_remote_images_are_refused(self):
        p = self.product()
        p["images"] = ["https://cdn.example.com/their-photo.jpg"]
        self.save(p)
        with self.assertRaises(build.BuildError):
            self.render()

    def test_user_text_is_escaped(self):
        p = self.product()
        p["copy"]["subhead"] = "<script>alert(1)</script>"
        self.save(p)
        self.render()
        self.assertNotIn("<script>alert(1)</script>", self.page())
        self.assertIn("&lt;script&gt;", self.page())


class Sweep(Store):
    def test_clean_site_passes(self):
        self.render()
        r = build.sweep(os.path.join(self.d, "site"), build.load_teardowns(self.d), {"name": "Goldhour"})
        self.assertEqual(r["verdict"], "PASS", r["findings"])
        self.assertEqual(r["teardowns"], ["Lumora"])

    def test_copied_phrase_name_and_domain_fail(self):
        p = self.product()
        p["copy"]["subhead"] = "Turn any room into golden hour with the lamp that broke the internet."
        p["copy"]["description"] = "Better than Lumora. See lumora.co for more."
        self.save(p)
        self.render()
        code, out, _ = run("--dir", self.d, "sweep")
        self.assertEqual(code, 2)
        r = build.sweep(os.path.join(self.d, "site"), build.load_teardowns(self.d), {"name": "Goldhour"})
        kinds = set(f["kind"] for f in r["findings"])
        self.assertEqual(kinds, {"phrase", "name", "domain"})
        self.assertTrue(any(f["quote"].startswith("turn any room into golden hour with the lamp")
                            for f in r["findings"]))

    def test_short_shared_offer_words_are_fine(self):
        # the same offer structure (buy 2 get 1) is what "clone what a store does" means
        self.assertEqual(build.shared_runs("Buy 2, get 1 free today", "Buy 2, get 1 free", 6), [])

    def test_their_name_in_an_image_file_fails(self):
        shutil.copy(os.path.join(self.d, "images", "lamp-wall.svg"), os.path.join(self.d, "images", "lumora-hero.svg"))
        p = self.product()
        p["images"].append("images/lumora-hero.svg")
        self.save(p)
        self.render()
        r = build.sweep(os.path.join(self.d, "site"), build.load_teardowns(self.d), {"name": "Goldhour"})
        self.assertIn("image", set(f["kind"] for f in r["findings"]))

    def test_visible_text_ignores_scripts_but_reads_alt_text(self):
        t = build._Text('<p>Hi</p><script>var lumora=1</script><img alt="Lumora lamp" src="x.png">')
        self.assertIn("Lumora lamp", t.text)
        self.assertNotIn("var lumora", t.text)
        self.assertEqual(t.links, ["x.png"])


class CheckAndApprove(Store):
    def test_test_links_block_publishing(self):
        self.render()
        r = build.check(self.d, TODAY)
        self.assertFalse(r["ready"])
        self.assertTrue(any(i["what"] == "checkout one" and "TEST" in i["detail"] for i in r["items"]))

    def test_ready_then_the_exact_yes(self):
        self.go_live_links()
        self.render()
        r = build.check(self.d, TODAY)
        self.assertTrue(r["ready"], [i for i in r["items"] if i["level"] == "ERROR"])
        self.assertEqual(r["yes_line"], "yes, publish goldhour.co")
        with self.assertRaises(build.BuildError):
            build.approve(self.d, "ok ship it", TODAY)
        self.assertFalse(os.path.exists(os.path.join(self.d, "site", "launch.json")))
        doc = build.approve(self.d, "Yes, publish goldhour.co", TODAY)
        self.assertEqual(doc["said"], "Yes, publish goldhour.co")
        self.assertEqual(len(doc["sha256"]), 64)

    def test_copy_lint_errors_block_publishing(self):
        self.go_live_links()
        p = self.product()
        p["copy"]["subhead"] = "Only 3 left. Helps you sleep better."
        self.save(p)
        self.render()
        r = build.check(self.d, TODAY)
        self.assertFalse(r["ready"])
        self.assertTrue(any(i["what"] == "copy" and i["level"] == "ERROR" for i in r["items"]))

    def test_missing_contact_email_blocks_publishing(self):
        self.go_live_links()
        cfg_path = os.path.join(self.d, "config.json")
        with open(cfg_path) as fh:
            cfg = json.load(fh)
        cfg["store"].pop("email")
        with open(cfg_path, "w") as fh:
            json.dump(cfg, fh)
        with open(os.path.join(self.d, "brand.json")) as fh:
            b = json.load(fh)
        b["email"] = ""
        with open(os.path.join(self.d, "brand.json"), "w") as fh:
            json.dump(b, fh)
        self.render()
        r = build.check(self.d, TODAY)
        self.assertTrue(any(i["what"] == "contact" and i["level"] == "ERROR" for i in r["items"]))

    def test_link_rules(self):
        self.assertEqual(build.link_problem(LIVE_ONE), "")
        self.assertIn("TEST", build.link_problem("https://buy.stripe.com/test_abc123"))
        self.assertIn("not a Stripe", build.link_problem("https://pay.example.com/abc"))
        self.assertEqual(build.link_problem(""), "missing")


if __name__ == "__main__":
    unittest.main()
