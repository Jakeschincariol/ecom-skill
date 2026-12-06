import csv
import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

ship = load("ecom-ship", "ship")

CONFIG = os.path.join(ROOT, "ecom-books", "config.example.json")
ORDERS = os.path.join(FIX, "ecom-ship", "orders.csv")
EXPORT = os.path.join(FIX, "ecom-ship", "export.csv")
TODAY = "2026-12-06"


def cfg(**over):
    with open(CONFIG, encoding="utf-8") as fh:
        c = json.load(fh)
    c["ship"].update(over)
    return c


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = ship.main(argv)
    return code, out.getvalue(), err.getvalue()


def raw(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


class Rules(unittest.TestCase):
    def test_from_the_example_config(self):
        self.assertEqual(ship.rules(cfg()), {"lead": 5, "fast": 7, "slow": 12, "late_after": 18})

    def test_defaults_and_a_single_transit_number(self):
        self.assertEqual(ship.rules({})["slow"], 12)
        self.assertEqual(ship.rules({"ship": {"transit_days": 9}})["fast"], 9)
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("ship.transit_days", ship.load_config(d)["_defaults_used"])


class Import(unittest.TestCase):
    def test_columns_are_found_and_emails_hashed(self):
        rows = ship.normalise(raw(EXPORT))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["order_id"], "1001")              # "#1001" -> 1001
        self.assertEqual(rows[1]["total"], "98.00")
        self.assertEqual(rows[1]["qty"], "3")
        self.assertEqual(rows[0]["email_hash"], ship.email_hash("AVA@example.com "))
        self.assertEqual(len(rows[0]["email_hash"]), 16)
        self.assertNotIn("@", json.dumps(rows))                     # no raw email anywhere

    def test_map_overrides_and_missing_columns(self):
        data = [{"Ref": "A1", "When": "2026-12-01", "Product": "Lamp"}]
        rows = ship.normalise(data, ship.parse_map("order_id=Ref,date=When"))
        self.assertEqual((rows[0]["order_id"], rows[0]["date"], rows[0]["items"]), ("A1", "2026-12-01", "Lamp"))
        with self.assertRaises(ship.ShipError):
            ship.normalise([{"Ref": "A1"}])
        with self.assertRaises(ship.ShipError):
            ship.normalise(data, {"order_id": "Nope"})

    def test_merge_keeps_what_is_there(self):
        existing = ship.read_orders(ORDERS)
        rows, added = ship.merge(existing, ship.normalise(raw(EXPORT)))
        self.assertEqual(added, [])                                  # 1001-1005 are already there
        self.assertEqual(rows[0]["tracking"], "YT1001")


class Late(unittest.TestCase):
    def setUp(self):
        self.orders = ship.read_orders(ORDERS)

    def test_states(self):
        self.assertEqual([ship.state(o) for o in self.orders],
                         ["delivered", "shipped", "shipped", "paid", "paid", "paid", "refunded"])

    def test_the_three_kinds_of_late(self):
        late = ship.late_orders(cfg(), self.orders, TODAY)
        self.assertEqual([x["order_id"] for x in late], ["1006", "1002", "1004"])
        self.assertIn("FTC", late[0]["why"][0])                      # 34 days, never shipped
        self.assertIn("refund", late[0]["action"])
        self.assertIn("in transit 18 days", late[1]["why"][0])
        self.assertIn("not delivered 22 days", late[1]["why"][1])
        self.assertIn("lead time is 5", late[2]["why"][0])

    def test_on_time_orders_are_not_late(self):
        late = ship.late_orders(cfg(), self.orders, TODAY)
        ids = [x["order_id"] for x in late]
        for ok in ("1001", "1003", "1005", "1007"):                  # delivered, in window, new, refunded
            self.assertNotIn(ok, ids)
        self.assertEqual(ship.late_orders(cfg(), [], TODAY), [])

    def test_summary(self):
        s = ship.summary(cfg(), self.orders, TODAY)
        self.assertEqual(s["by_status"], {"paid": 3, "shipped": 2, "delivered": 1, "refunded": 1, "cancelled": 0})
        self.assertEqual(s["late"], 3)
        self.assertEqual(s["delivered_days_median"], 14)


class Promise(unittest.TestCase):
    def test_from_the_config(self):
        p = ship.promise(cfg(), [])
        self.assertEqual((p["arrive_min"], p["arrive_max"]), (12, 17))
        self.assertIn("Ships within 5 days", p["text"])
        self.assertIn("12 to 17 days", p["text"])
        self.assertNotIn("fast", p["text"].lower())
        self.assertIn("starts at 10", p["note"])

    def test_real_deliveries_break_a_short_promise(self):
        orders = []
        for i in range(10):
            day = datetime.date(2026, 11, 1) + datetime.timedelta(days=12 + 2 * i)
            orders.append({"order_id": str(i), "date": "2026-11-01", "delivered_on": day.isoformat()})
        p = ship.promise(cfg(), orders)
        self.assertFalse(p["ok"])
        self.assertEqual(p["p90_days"], 28)
        self.assertIn("12 to 28 days", p["honest_text"])

    def test_real_deliveries_that_keep_the_promise(self):
        orders = [{"order_id": str(i), "date": "2026-11-01", "delivered_on": "2026-11-14"} for i in range(12)]
        p = ship.promise(cfg(), orders)
        self.assertTrue(p["ok"])
        self.assertIn("holds", p["note"])


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        shutil.copy(CONFIG, os.path.join(self.d, "config.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_import_track_deliver(self):
        code, out, _ = run(["import", EXPORT, "--dir", self.d])
        self.assertEqual(code, 0)
        self.assertIn("Imported 5 new orders", out)
        code, out, _ = run(["import", EXPORT, "--dir", self.d])
        self.assertIn("Imported 0 new orders (5 already there)", out)
        with open(os.path.join(self.d, "orders.csv"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertTrue(text.startswith(",".join(ship.HEADER)))
        self.assertNotIn("@", text)
        run(["track", "1004", "--dir", self.d, "--carrier", "Example Post", "--tracking", "EP1", "--shipped-on", "2026-12-03"])
        run(["delivered", "1001", "--dir", self.d, "--on", "2026-11-26"])
        rows = dict((r["order_id"], r) for r in ship.read_orders(os.path.join(self.d, "orders.csv")))
        self.assertEqual(ship.state(rows["1004"]), "shipped")
        self.assertEqual(ship.state(rows["1001"]), "delivered")
        code, _, err = run(["track", "9999", "--dir", self.d, "--tracking", "X"])
        self.assertEqual(code, 1)
        self.assertIn("no order 9999", err)

    def test_late_text_and_empty_store(self):
        code, out, _ = run(["late", "--dir", self.d, "--today", TODAY])
        self.assertIn("No orders", out)
        shutil.copy(ORDERS, os.path.join(self.d, "orders.csv"))
        code, out, _ = run(["late", "--dir", self.d, "--today", TODAY])
        self.assertIn("3 late orders of 7", out)
        self.assertIn("only contacted after your yes", out)


if __name__ == "__main__":
    unittest.main()
