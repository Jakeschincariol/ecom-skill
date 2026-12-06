import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from _load import load, FIX

ads = load("ecom-ads", "ads")
FX = os.path.join(FIX, "ecom-ads")
TODAY = datetime.date(2026, 12, 6)


def read(name):
    with open(os.path.join(FX, name), encoding="utf-8") as fh:
        return fh.read()


def product():
    return json.loads(read("product.json"))


def tds():
    return ads.teardowns(FX)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = ads.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def msgs(res):
    return " | ".join("%s %s %s" % (f["severity"], f["category"], f["message"]) for f in res["findings"])


class Hooks(unittest.TestCase):
    def test_bank_from_the_product(self):
        bank = ads.hook_bank(product(), tds())
        texts = [h["text"] for h in bank["hooks"]]
        self.assertEqual(len(texts), 10)
        self.assertIn("Watch what the Sunset Lamp does in five seconds", texts)
        self.assertIn("A gift under $50 that is not another candle", texts)
        tested = [h for h in bank["hooks"] if h["angle"] == "tested"][0]
        self.assertIn("really used it", tested["needs"])

    def test_market_hooks_are_listed_not_reused(self):
        bank = ads.hook_bank(product(), tds())
        self.assertEqual(len(bank["seen"]), 4)
        own = " ".join(h["text"] for h in bank["hooks"])
        for s in bank["seen"]:
            self.assertEqual(ads.shared_runs(own, s["hook"], 5), [])

    def test_no_price_no_price_hooks(self):
        bank = ads.hook_bank({"name": "Thing"})
        self.assertFalse(any(h["angle"] in ("gift", "price") for h in bank["hooks"]))

    def test_price_up(self):
        self.assertEqual(ads.price_up(49), "$50")
        self.assertEqual(ads.price_up(50), "$55")
        self.assertEqual(ads.price_up(240), "$250")


class Script(unittest.TestCase):
    def test_beats_cover_the_length(self):
        b = ads.beats(15)
        self.assertEqual(b[0], ("hook", 0.0, 2.0))
        self.assertEqual(b[-1][2], 15.0)
        for (_, _, end), (_, start, _) in zip(b, b[1:]):
            self.assertEqual(end, start)
        with self.assertRaises(ads.AdsError):
            ads.beats(90)

    def test_paid_creator_script_discloses_first(self):
        doc = ads.build_script(product(), json.loads(read("brand.json")), "Watch this", 15, "Sam", True)
        first = doc["shots"][0]
        self.assertTrue(first["on_screen"].startswith("Ad: "))
        self.assertTrue(first["voice"].startswith("Ad. "))
        self.assertTrue(doc["caption"].startswith("#ad "))
        self.assertEqual(doc["status"], "draft")
        res = ads.lint_script(doc, product(), tds(), TODAY)
        self.assertEqual(res["errors"], 0, msgs(res))

    def test_offer_beat_uses_the_real_bundle(self):
        doc = ads.build_script(product(), {"domain": "goldhour.co"}, "Watch this", 15)
        offer = [s for s in doc["shots"] if s["beat"] == "offer"][0]
        self.assertEqual(offer["on_screen"], "Buy 2, get 1 free")
        self.assertEqual(doc["shots"][-1]["voice"], "Get it at goldhour.co.")
        self.assertEqual(len([s for s in doc["shots"] if s["beat"] == "demo"]), 3)


class Disclosure(unittest.TestCase):
    def test_clear_disclosure_at_the_start_passes(self):
        res = ads.lint_ad(read("caption-good.txt"), product(), tds(), paid=True, today=TODAY)
        self.assertEqual(res["errors"], 0, msgs(res))

    def test_ambiguous_tags_are_not_a_disclosure(self):
        res = ads.lint_ad("love this lamp #sp #collab", {}, (), paid=True, today=TODAY)
        self.assertIn("ERROR disclosure only an unclear tag", msgs(res))

    def test_missing_disclosure(self):
        res = ads.lint_ad("love this lamp", {}, (), paid=True, today=TODAY)
        self.assertIn("no ad disclosure", msgs(res))

    def test_late_hashtag_and_copied_hook(self):
        res = ads.lint_ad(read("caption-late.txt"), product(), tds(), paid=True, today=TODAY)
        m = msgs(res)
        self.assertIn("WARN disclosure the disclosure comes late", m)
        self.assertIn("ERROR copying copies 8 words from Lumora", m)

    def test_video_needs_it_on_screen_and_said(self):
        res = ads.lint_ad("#ad new lamp", {}, (), paid=True, on_screen="new lamp", voice="new lamp", video=True,
                          today=TODAY)
        m = msgs(res)
        self.assertIn("no 'Ad' on screen", m)
        self.assertIn("not said out loud", m)

    def test_claims_come_from_ecom_copy(self):
        res = ads.lint_ad("Only 3 left, helps you sleep better", {}, (), today=TODAY)
        cats = set(f["category"] for f in res["findings"] if f["severity"] == "ERROR")
        self.assertEqual(cats, {"scarcity", "health"})

    def test_without_ecom_copy_it_says_so(self):
        res = ads.lint_ad("Only 3 left", {}, (), today=TODAY, cl=False)
        self.assertIn("claims were not checked", msgs(res))


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for f in ("product.json", "config.json", "brand.json"):
            shutil.copy(os.path.join(FX, f), self.tmp)
        shutil.copytree(os.path.join(FX, "teardown"), os.path.join(self.tmp, "teardown"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_hooks_script_approve(self):
        self.assertEqual(run("--dir", self.tmp, "hooks", "--write")[0], 0)
        code, out, _ = run("--dir", self.tmp, "--today", "2026-12-06", "script", "--hook", "h1", "--creator", "Sam")
        self.assertEqual(code, 0, out)
        slug = "sunset-lamp-h1"
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "ads", slug + ".md")))
        code, _, err = run("--dir", self.tmp, "approve", slug, "--yes", "sure, go for it")
        self.assertEqual(code, 1)
        self.assertIn("yes, run ad %s" % slug, err)
        code, out, _ = run("--dir", self.tmp, "--today", "2026-12-06", "approve", slug, "--yes", "Yes, run ad %s" % slug)
        self.assertEqual(code, 0)
        with open(os.path.join(self.tmp, "ads", slug + ".json")) as fh:
            doc = json.load(fh)
        self.assertEqual(doc["status"], "approved")
        self.assertEqual(doc["approval"]["said"], "Yes, run ad %s" % slug)

    def test_approve_refuses_while_lint_fails(self):
        run("--dir", self.tmp, "script", "--hook", "Only 3 left, grab yours", "--slug", "bad")
        code, _, err = run("--dir", self.tmp, "approve", "bad", "--yes", "yes, run ad bad")
        self.assertEqual(code, 1)
        self.assertIn("lint has", err)


if __name__ == "__main__":
    unittest.main()
