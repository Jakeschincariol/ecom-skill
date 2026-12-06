import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

support = load("ecom-support", "support")

CONFIG = os.path.join(ROOT, "ecom-books", "config.example.json")
ORDERS = os.path.join(FIX, "ecom-support", "orders.csv")
MACROS = os.path.join(ROOT, "ecom-support", "macros.example.json")
with open(os.path.join(FIX, "ecom-support", "messages.json"), encoding="utf-8") as _fh:
    MSG = json.load(_fh)
TODAY = "2026-12-06"


def cfg(**support_over):
    with open(CONFIG, encoding="utf-8") as fh:
        c = json.load(fh)
    c.setdefault("support", {}).update(support_over)
    return c


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = support.main(argv)
    return code, out.getvalue(), err.getvalue()


def draft(key_or_text, **kw):
    text = MSG.get(key_or_text, key_or_text)
    orders = support.read_orders(ORDERS)
    order = support.find_order(orders, text, kw.pop("order_id", ""), kw.pop("email", ""))
    return support.draft_reply(kw.pop("config", cfg()), support.BUILT_IN, text, order, kw.pop("today", TODAY))


class Classify(unittest.TestCase):
    def test_each_intent(self):
        for intent in ("wismo", "refund", "damaged", "change_address", "other"):
            self.assertEqual(support.classify(MSG[intent])["intent"], intent, intent)

    def test_damaged_beats_refund_and_other_needs_a_human(self):
        c = support.classify(MSG["damaged"])
        self.assertIn("refund", c["hits"])
        self.assertEqual(c["intent"], "damaged")
        self.assertTrue(support.classify(MSG["other"])["needs_human"])

    def test_text_aimed_at_an_ai_is_flagged(self):
        c = support.classify(MSG["injection"])
        self.assertTrue(c["needs_human"])
        self.assertIn("treated as data", c["why"][0])

    def test_words_not_parts_of_words(self):
        self.assertEqual(support.classify("I returned from holiday, nice lamp!")["intent"], "other")

    def test_order_numbers(self):
        self.assertEqual(support.order_number(MSG["wismo"]), "1002")
        self.assertEqual(support.order_number(MSG["change_address"]), "1004")
        self.assertEqual(support.order_number("order 1003 please"), "1003")
        self.assertEqual(support.order_number("hi there"), "")


class Drafts(unittest.TestCase):
    def test_late_in_transit_is_honest(self):
        r = draft("wismo")
        self.assertEqual((r["intent"], r["case"], r["order_id"]), ("wismo", "shipped_late", "1002"))
        self.assertIn("YT1002", r["draft"])
        self.assertIn("taking longer than the usual 7 to 12 days", r["draft"])
        self.assertEqual(r["problems"], [])

    def test_not_shipped_yet(self):
        r = draft("Where's my order? #1005")
        self.assertEqual(r["case"], "paid")
        self.assertIn("within 5 days", r["draft"])
        late = draft("Where's my order? #1004")
        self.assertEqual(late["case"], "paid_late")
        self.assertIn("needs your yes", late["actions"][0])

    def test_refund_in_and_out_of_the_window(self):
        r = draft("refund")
        self.assertEqual(r["case"], "in_window")
        self.assertIn("$49.00", r["draft"])
        self.assertNotIn("refunded", r["draft"].lower())
        self.assertIn("needs your yes", r["actions"][0])
        out = draft("refund", config=cfg(return_window_days=7))
        self.assertEqual(out["case"], "out_of_window")
        self.assertEqual(out["actions"], [])

    def test_damaged_follows_the_policy(self):
        self.assertIn("replacement or refund $49.00", draft("damaged")["draft"])
        only = draft("damaged", config=cfg(damaged="replace"))
        self.assertIn("send you a replacement", only["draft"])
        self.assertNotIn("refund", only["draft"].lower())

    def test_address_change_before_and_after_shipping(self):
        self.assertEqual(draft("change_address")["case"], "paid")
        r = draft("change my address please, order 1002")
        self.assertEqual(r["case"], "shipped")
        self.assertIn("can no longer change the address", r["draft"])

    def test_no_order_asks_for_the_number(self):
        r = draft("Where is my order??")
        self.assertEqual(r["case"], "no_order")
        self.assertIn("order number", r["draft"])

    def test_found_by_email_hash(self):
        r = draft("I'd like a refund", email="Cleo@Example.com")
        self.assertEqual(r["order_id"], "1003")

    def test_refunded_orders_go_to_a_human(self):
        r = draft("where is my order 1007")
        self.assertEqual(r["case"], "handoff")
        self.assertTrue(r["needs_human"])

    def test_sign_off_uses_the_store_name(self):
        self.assertTrue(draft("other")["draft"].endswith("The Goldhour team"))


class Promises(unittest.TestCase):
    def test_overpromises_are_caught(self):
        for bad in ("It is guaranteed to arrive", "100% satisfaction", "We have refunded your order",
                    "Your refund has been issued", "It will arrive tomorrow", "Free returns, no questions asked"):
            self.assertTrue(support.check_draft(bad), bad)
        self.assertEqual(support.check_draft("We can refund it once you confirm."), [])

    def test_every_built_in_and_example_macro_is_clean(self):
        with open(MACROS, encoding="utf-8") as fh:
            ex = json.load(fh)
        for intent in support.INTENTS:
            for case, text in list(support.BUILT_IN[intent].items()) + list(ex[intent].items()):
                self.assertEqual(support.check_draft(text), [], "%s/%s" % (intent, case))

    def test_a_custom_macro_that_overpromises_is_flagged(self):
        macros = support.load_macros("/nonexistent")
        macros["damaged"]["replace_or_refund"] = "Sorry! We have refunded {total} already."
        order = support.find_order(support.read_orders(ORDERS), MSG["damaged"])
        r = support.draft_reply(cfg(), macros, MSG["damaged"], order, TODAY)
        self.assertTrue(r["problems"])
        self.assertTrue(r["needs_human"])


class Yes(unittest.TestCase):
    def test_clear_yes_only(self):
        for ok in ("yes", "Yes, send it", "ok go ahead", "approved"):
            self.assertTrue(support.is_yes(ok), ok)
        for no in ("", "no", "not yet", "yes but wait", "don't send", "maybe", "hold off"):
            self.assertFalse(support.is_yes(no), no)


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        shutil.copy(CONFIG, os.path.join(self.d, "config.json"))
        shutil.copy(ORDERS, os.path.join(self.d, "orders.csv"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_draft_then_approve_word_for_word(self):
        code, out, _ = run(["draft", "--dir", self.d, "--today", TODAY, "--text", MSG["damaged"]])
        self.assertEqual(code, 0)
        self.assertIn("D-001  damaged / order 1001, draft only", out)
        self.assertIn("Nothing is sent", out)
        code, _, err = run(["approve", "D-001", "--dir", self.d, "--yes", "no wait"])
        self.assertEqual(code, 1)
        self.assertIn("not a clear yes", err)
        code, out, _ = run(["approve", "D-001", "--dir", self.d, "--today", TODAY, "--yes", "Yes, send it"])
        self.assertEqual(code, 0)
        with open(os.path.join(self.d, "support", "drafts.json"), encoding="utf-8") as fh:
            d = json.load(fh)["drafts"][0]
        self.assertEqual((d["status"], d["yes"], d["approved_on"]), ("approved", "Yes, send it", TODAY))
        code, _, err = run(["approve", "D-001", "--dir", self.d, "--yes", "yes"])
        self.assertIn("already approved", err)

    def test_the_email_is_never_stored(self):
        run(["draft", "--dir", self.d, "--today", TODAY, "--text", "refund please", "--email", "cleo@example.com"])
        with open(os.path.join(self.d, "support", "drafts.json"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn("cleo@example.com", text)
        self.assertIn('"order_id": "1003"', text)

    def test_injection_draft_needs_a_human(self):
        code, out, _ = run(["draft", "--dir", self.d, "--today", TODAY, "--text", MSG["injection"]])
        self.assertIn("NEEDS A HUMAN", out)


if __name__ == "__main__":
    unittest.main()
