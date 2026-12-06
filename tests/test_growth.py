import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import load, ROOT, FIX

growth = load("ecom-growth", "growth")

FUNNEL = os.path.join(FIX, "ecom-growth", "funnel.json")
EXPERIMENT = os.path.join(FIX, "ecom-growth", "experiment.json")
CONFIG = os.path.join(ROOT, "ecom-books", "config.example.json")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = growth.main(argv)
    return code, out.getvalue(), err.getvalue()


def steps(*counts):
    return [{"name": "s%d" % i, "count": c} for i, c in enumerate(counts)]


class Funnel(unittest.TestCase):
    def test_reads_the_posthog_funnel_shape(self):
        f = growth.funnel_steps(read(FUNNEL))
        self.assertEqual(len(f), 1)
        self.assertEqual([s["count"] for s in f[0]["steps"]], [12840, 5264, 2953, 771])
        self.assertEqual(f[0]["steps"][0]["name"], "Viewed product")      # custom_name wins
        self.assertEqual(f[0]["steps"][3]["median_seconds"], 112.0)

    def test_steps_are_put_in_order(self):
        raw = read(FUNNEL)
        raw["results"].reverse()
        self.assertEqual(growth.funnel_steps(raw)[0]["steps"][0]["count"], 12840)

    def test_worst_step_is_checkout_to_purchase(self):
        res = growth.analyse_funnel(growth.funnel_steps(read(FUNNEL))[0]["steps"])
        self.assertTrue(res["enough"])
        self.assertEqual(res["worst"]["from"], "Started checkout")
        self.assertEqual(res["worst"]["to"], "Purchased")
        self.assertEqual(res["worst"]["drop_pct"], 73.9)
        self.assertEqual(res["worst"]["lost"], 2182)
        self.assertEqual(res["overall_pct"], 6.0)
        self.assertEqual(res["too_close"], [])
        self.assertIn("shipping cost", res["questions"][0])

    def test_wilson_range_brackets_the_rate(self):
        lo, hi = growth.wilson(2182, 2953)
        self.assertLess(lo, 2182 / 2953.0)
        self.assertGreater(hi, 2182 / 2953.0)
        self.assertEqual(growth.wilson(0, 0), (0.0, 1.0))

    def test_too_little_data_means_no_finding(self):
        res = growth.analyse_funnel(steps(64, 30, 10))
        self.assertFalse(res["enough"])
        self.assertIsNone(res["worst"])
        self.assertEqual(res["short_by"], 36)
        self.assertIn("Not enough data", growth.funnel_report(res))

    def test_thin_steps_are_not_ranked(self):
        res = growth.analyse_funnel(steps(400, 300, 20, 1))
        self.assertTrue(res["drops"][2]["thin"])
        self.assertEqual(res["worst"]["from"], "s1")

    def test_overlapping_drops_are_too_close_to_call(self):
        res = growth.analyse_funnel(steps(200, 100, 52))
        self.assertEqual(len(res["too_close"]), 1)

    def test_a_count_that_goes_up_is_not_a_funnel(self):
        with self.assertRaises(growth.GrowthError):
            growth.analyse_funnel(steps(100, 120))

    def test_empty_and_breakdown_results(self):
        with self.assertRaises(growth.GrowthError):
            growth.funnel_steps({"results": []})
        bd = {"results": [[{"name": "a", "order": 0, "count": 200, "breakdown_value": ["Mobile"]},
                           {"name": "b", "order": 1, "count": 50, "breakdown_value": ["Mobile"]}],
                          [{"name": "a", "order": 0, "count": 150, "breakdown_value": ["Desktop"]},
                           {"name": "b", "order": 1, "count": 90, "breakdown_value": ["Desktop"]}]]}
        f = growth.funnel_steps(bd)
        self.assertEqual([x["breakdown"] for x in f], [["Mobile"], ["Desktop"]])


class Experiment(unittest.TestCase):
    def setUp(self):
        self.name, self.variants = growth.variants_from(read(EXPERIMENT))

    def test_reads_posthog_experiment_results(self):
        self.assertEqual(self.name, "Product page v2")
        self.assertEqual([v["key"] for v in self.variants], ["control", "free-shipping", "video-hero"])
        self.assertEqual(self.variants[1]["orders"], 273)
        self.assertEqual(self.variants[1]["revenue"], 17248)
        self.assertEqual(self.variants[1]["revenue_ss"], 1224510)

    def test_the_worked_example(self):
        r = growth.readout(self.name, self.variants, read(CONFIG))
        fs = r["variants"][1]
        self.assertEqual(r["verdict"], "winner")
        self.assertEqual(r["leader"], "free-shipping")
        self.assertEqual(r["primary_metric"], "revenue_per_visitor")
        self.assertEqual(r["revenue_model"], "normal")
        self.assertEqual(r["variants"][0]["revenue_per_visitor"], 2.94)
        self.assertEqual(fs["revenue_per_visitor"], 4.11)
        self.assertEqual(r["variants"][2]["revenue_per_visitor"], 3.02)
        self.assertEqual(fs["rpv_lift_pct"], 39.7)
        self.assertEqual(fs["conversion_lift_pct"], 30.0)
        self.assertGreater(fs["p_best_revenue"], 0.99)
        self.assertGreater(fs["p_best_conversion"], 0.98)
        lo, hi = fs["rpv_lift_interval_pct"]
        self.assertTrue(0 < lo < 39.7 < hi)

    def test_seeded_so_the_same_input_gives_the_same_answer(self):
        a = growth.readout(self.name, self.variants, None, seed=7, draws=4000)
        b = growth.readout(self.name, self.variants, None, seed=7, draws=4000)
        self.assertEqual(a["variants"], b["variants"])
        probs = sum(v["p_best_conversion"] for v in a["variants"])
        self.assertAlmostEqual(probs, 1.0, places=3)

    def test_identical_variants_are_no_winner(self):
        vs = [growth.parse_variant("control:4000:200:9800"), growth.parse_variant("b:4000:200:9800")]
        r = growth.readout("tie", vs, None, draws=4000)
        self.assertEqual(r["verdict"], "no clear winner")
        self.assertTrue(0.4 < r["variants"][1]["p_best_conversion"] < 0.6)
        self.assertIn("fixed", r["notes"][0])

    def test_small_samples_keep_running_even_when_ahead(self):
        vs = [growth.parse_variant("control:300:5:245"), growth.parse_variant("b:300:30:1470")]
        r = growth.readout("small", vs, None, draws=4000)
        self.assertGreater(r["variants"][1]["p_best_revenue"], 0.99)
        self.assertEqual(r["verdict"], "keep running")
        self.assertIn("needs 200 more", r["why"])

    def test_control_can_win(self):
        vs = [growth.parse_variant("control:5000:350"), growth.parse_variant("b:5000:250")]
        r = growth.readout("worse", vs, None, draws=4000)
        self.assertEqual(r["primary_metric"], "conversion")       # no revenue given
        self.assertEqual(r["verdict"], "control wins")

    def test_posthog_chance_to_win_is_shown_next_to_ours(self):
        raw = read(EXPERIMENT)
        raw["conversion"]["variant_results"][0]["chance_to_win"] = 0.991
        _, vs = growth.variants_from(raw)
        r = growth.readout("x", vs, None, draws=2000)
        self.assertEqual(r["variants"][1]["posthog_chance_to_win_conversion"], 0.991)
        self.assertIn("PostHog's chance to win (conversion) 99.1%", growth.experiment_report(r))

    def test_bad_input(self):
        with self.assertRaises(growth.GrowthError):
            growth.readout("x", [growth.parse_variant("control:10:20")], None)
        with self.assertRaises(growth.GrowthError):
            growth.readout("x", [growth.parse_variant("a:100:120"), growth.parse_variant("b:100:1")], None)
        with self.assertRaises(growth.GrowthError):
            growth.parse_variant("control-100-5")
        with self.assertRaises(growth.GrowthError):
            growth.variants_from({"name": "nothing"})

    def test_the_ends_never_read_as_certain(self):
        self.assertEqual(growth._pct(1.0), ">99.9%")
        self.assertEqual(growth._pct(0.0), "<0.1%")
        self.assertEqual(growth._pct(0.974), "97.4%")


class Changes(unittest.TestCase):
    def test_yes_is_recorded_word_for_word(self):
        data = {"changes": []}
        c = growth.propose(data, "Free shipping", "73.9% leave at checkout", "Show free shipping", "2026-12-06")
        self.assertEqual(c["status"], "proposed")
        growth.approve(data, "CH-001", "Yes, ship it!", "2026-12-06")
        self.assertEqual(data["changes"][0]["yes"], "Yes, ship it!")
        self.assertEqual(data["changes"][0]["approved_on"], "2026-12-06")

    def test_anything_but_a_clear_yes_is_refused(self):
        for text in ("", "no", "not yet", "wait", "yes but hold off", "maybe", "don't ship it"):
            data = {"changes": []}
            growth.propose(data, "t", "w", "c", "2026-12-06")
            with self.assertRaises(growth.GrowthError, msg=text):
                growth.approve(data, "CH-001", text, "2026-12-06")
            self.assertEqual(data["changes"][0]["status"], "proposed")

    def test_done_needs_an_approval_first(self):
        data = {"changes": []}
        growth.propose(data, "t", "w", "c", "2026-12-06")
        with self.assertRaises(growth.GrowthError):
            growth.mark_done(data, "CH-001", "link", "2026-12-06")
        growth.reject(data, "CH-001", "not now", "2026-12-06")
        with self.assertRaises(growth.GrowthError):
            growth.approve(data, "CH-001", "yes", "2026-12-06")

    def test_a_proposal_needs_evidence(self):
        with self.assertRaises(growth.GrowthError):
            growth.propose({"changes": []}, "t", "", "c", "2026-12-06")


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        shutil.copy(CONFIG, os.path.join(self.d, "config.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_data_no_findings(self):
        code, out, _ = run(["daily", "--dir", self.d, "--today", "2026-12-06"])
        self.assertEqual(code, 0)
        self.assertIn("No data, no findings", out)

    def test_the_whole_loop(self):
        code, out, err = run(["funnel", FUNNEL, "--dir", self.d, "--today", "2026-12-06"])
        self.assertEqual(code, 0)
        self.assertIn("Worst step: Started checkout -> Purchased, 73.9% leave", out)
        self.assertIn("growth.min_funnel_users", err)                    # defaulted keys are reported
        self.assertTrue(os.path.exists(os.path.join(self.d, "growth", "funnel-2026-12-06.json")))
        code, out, _ = run(["experiment", EXPERIMENT, "--dir", self.d, "--today", "2026-12-06"])
        self.assertIn("Verdict: WINNER", out)
        self.assertIn("Nothing is shipped yet", out)
        run(["propose", "--dir", self.d, "--today", "2026-12-06", "--title", "Ship free shipping",
             "--why", "99.9% best on revenue per visitor", "--change", "ship variant free-shipping"])
        code, _, err = run(["approve", "CH-001", "--dir", self.d, "--yes", "not yet"])
        self.assertEqual(code, 1)
        code, out, _ = run(["approve", "CH-001", "--dir", self.d, "--today", "2026-12-06", "--yes", "yes, ship it"])
        self.assertEqual(code, 0)
        self.assertIn("Recorded yes: 'yes, ship it'", out)
        code, out, _ = run(["daily", "--dir", self.d, "--today", "2026-12-06"])
        self.assertIn("worst step Started checkout -> Purchased", out)
        self.assertIn("winner, free-shipping leads", out)
        self.assertIn("0 waiting for your yes, 1 approved", out)
        run(["daily", "--dir", self.d, "--today", "2026-12-06"])
        with open(os.path.join(self.d, "growth", "daily.md"), encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().strip().splitlines()), 1)     # one line per day

    def test_experiment_from_the_command_line(self):
        code, out, _ = run(["experiment", "--dir", self.d, "--name", "Hero", "--variant", "control:600:30:1470",
                            "--variant", "video:600:31:1519", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["verdict"], "no clear winner")


if __name__ == "__main__":
    unittest.main()
