import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from evals.calibration import calibrate
from evals.cli import main
from evals.storage import Store

# Answers by the output prefix; ids listed in wrong.json get the opposite verdict (simulated drift,
# same adapter source). "crash" raises; "garbage" returns a score outside 0..1.
JUDGE = '''import json
from pathlib import Path
def evaluate(request):
    wrong = Path(__file__).with_name("wrong.json")
    flip = set(json.loads(wrong.read_text())) if wrong.exists() else set()
    output = request["observation"]["output"]
    if output == "crash":
        raise RuntimeError("judge down")
    if output == "garbage":
        return {"score": 7, "reason": "nonsense"}
    good = output.startswith("good") != (request["case"]["id"] in flip)
    return {"score": float(good), "reason": "good" if good else "bad"}
'''


def examples(positives, negatives):
    rows = [{"id": f"p{i}", "observation": {"output": f"good {i}"}, "label": "pass"} for i in range(positives)]
    return rows + [{"id": f"n{i}", "observation": {"output": f"bad {i}"}, "label": "fail"} for i in range(negatives)]


class CalibrationEdgeCaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "judge.py").write_text(JUDGE)
        self.store = self.root / ".evals" / "evals.db"
        self.judge = {"id": "judge", "type": "custom", "adapter": {"type": "python", "path": "judge.py"}}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, labels):
        path = self.root / "labels.json"
        path.write_text(json.dumps(labels))
        return path

    def labels(self, positives=2, negatives=2, judge=None):
        return self.write({"judge": judge or self.judge, "examples": examples(positives, negatives)})

    def flip(self, *ids):
        (self.root / "wrong.json").write_text(json.dumps(ids))

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["calibrate", *map(str, args), "--store", str(self.store)])
        return code, out.getvalue()

    def rejected(self, labels, message):
        with self.assertRaisesRegex(ValueError, message):
            calibrate(self.write(labels), store=self.store)
        self.assertEqual(Store(self.store).list("calibrations"), [])

    def test_rejects_labels_without_a_judge(self):
        self.rejected({"examples": examples(1, 1)}, "judge grader with an id")

    def test_rejects_a_judge_without_an_id(self):
        for judge in ({"type": "contains", "expected": "good"}, {"id": "", "type": "contains", "expected": "good"}):
            self.rejected({"judge": judge, "examples": examples(1, 1)}, "judge grader with an id")

    def test_rejects_an_invalid_judge_config(self):
        self.rejected({"judge": {"id": "j", "type": "vibes"}, "examples": examples(1, 1)}, "Unknown grader type")
        self.rejected({"judge": {"id": "j", "type": "contains"}, "examples": examples(1, 1)}, "requires expected")
        missing = {"id": "j", "type": "custom", "adapter": {"type": "python", "path": "nope.py"}}
        self.rejected({"judge": missing, "examples": examples(1, 1)}, "does not exist")

    def test_rejects_missing_or_empty_examples(self):
        self.rejected({"judge": self.judge}, "nonempty examples")
        self.rejected({"judge": self.judge, "examples": []}, "nonempty examples")

    def test_rejects_an_invalid_observation(self):
        for observation in (None, "text", {"output": 3}, {"tools": "refund"}):
            rows = examples(1, 1)
            rows[0]["observation"] = observation
            self.rejected({"judge": self.judge, "examples": rows}, "[Oo]bservation")

    def test_rejects_labels_with_only_passing_examples(self):
        self.rejected({"judge": self.judge, "examples": examples(3, 0)}, "Label both outcomes")

    def test_rejects_labels_with_only_failing_examples(self):
        self.rejected({"judge": self.judge, "examples": examples(0, 3)}, "Label both outcomes")

    def test_rejects_a_labels_file_that_is_not_an_object(self):
        self.rejected(examples(1, 1), "JSON object")

    def test_rejects_a_label_other_than_pass_or_fail(self):
        for label in ("PASS", "maybe", None, ["pass"]):
            rows = examples(1, 1)
            rows[1]["label"] = label
            self.rejected({"judge": self.judge, "examples": rows}, "Example 2 needs label")

    def test_judge_that_raises_counts_as_error_and_disagreement(self):
        rows = examples(2, 2)
        rows[0]["observation"]["output"] = "crash"
        record = calibrate(self.write({"judge": self.judge, "examples": rows}), store=self.store)
        self.assertEqual((record["errors"], record["tpr"], record["tnr"]), (1, 0.5, 1.0))
        (row,) = record["disagreements"]
        self.assertEqual((row["id"], row["label"]), ("p0", "pass"))
        self.assertTrue(row["judge"].startswith("error: RuntimeError: "))
        self.assertIn("judge down", row["judge"])

    def test_judge_with_an_invalid_verdict_counts_as_error_and_disagreement(self):
        rows = examples(2, 2)
        rows[3]["observation"]["output"] = "garbage"
        record = calibrate(self.write({"judge": self.judge, "examples": rows}), store=self.store)
        self.assertEqual((record["errors"], record["tpr"], record["tnr"]), (1, 1.0, 0.5))
        self.assertEqual([r["id"] for r in record["disagreements"]], ["n1"])
        self.assertIn("between 0 and 1", record["disagreements"][0]["judge"])

    def test_rates_and_wilson_intervals(self):
        self.flip("p0", "p1", "n0")
        record = calibrate(self.labels(10, 4), store=self.store)
        self.assertEqual((record["positives"], record["negatives"]), (10, 4))
        self.assertEqual((record["tpr"], record["tnr"]), (0.8, 0.75))
        for actual, expected in zip(record["tpr_ci"] + record["tnr_ci"], (0.4902, 0.9433, 0.3006, 0.9544)):
            self.assertAlmostEqual(actual, expected, places=4)
        self.flip(*[f"n{i}" for i in range(4)])
        record = calibrate(self.labels(10, 4), store=self.store)
        self.assertEqual((record["tpr"], record["tpr_ci"][1]), (1.0, 1.0))
        self.assertEqual((record["tnr"], record["tnr_ci"][0]), (0.0, 0.0))

    def test_disagreements_list_each_mismatch_with_both_verdicts(self):
        self.flip("p1", "n0")
        record = calibrate(self.labels(3, 3), store=self.store)
        self.assertEqual(record["disagreements"], [{"id": "p1", "label": "pass", "judge": "failed"},
                                                   {"id": "n0", "label": "fail", "judge": "passed"}])
        self.assertEqual(record["errors"], 0)

    def test_examples_without_ids_are_numbered_by_position(self):
        rows = [{k: v for k, v in row.items() if k != "id"} for row in examples(1, 1)]
        rows[1]["observation"]["output"] = "good anyway"
        record = calibrate(self.write({"judge": self.judge, "examples": rows}), store=self.store)
        self.assertEqual(record["disagreements"], [{"id": "2", "label": "fail", "judge": "passed"}])

    def test_fingerprint_changes_when_adapter_source_changes(self):
        first = calibrate(self.labels(), store=self.store)
        (self.root / "judge.py").write_text(JUDGE + "# prompt tweak\n")
        second = calibrate(self.labels(), store=self.store)
        self.assertNotEqual(first["judge_fingerprint"], second["judge_fingerprint"])
        self.assertEqual(first["labels_sha256"], second["labels_sha256"])
        self.assertIn("judge or labels changed", second["baseline"])

    def test_fingerprint_changes_when_judge_config_changes(self):
        first = calibrate(self.labels(), store=self.store)
        second = calibrate(self.labels(judge={**self.judge, "version": "model-2026-12-01"}), store=self.store)
        third = calibrate(self.labels(judge={**self.judge, "version": "model-2026-12-01", "rubric": "be strict"}),
                          store=self.store)
        self.assertEqual(len({first["judge_fingerprint"], second["judge_fingerprint"], third["judge_fingerprint"]}), 3)
        self.assertIn("judge or labels changed", third["baseline"])

    def test_fingerprint_is_stable_when_nothing_changes(self):
        first = calibrate(self.labels(), store=self.store)
        self.flip("p0")  # behaviour changes, pinned judge does not
        second = calibrate(self.labels(), store=self.store)
        self.assertEqual(first["judge_fingerprint"], second["judge_fingerprint"])
        self.assertEqual(second["baseline"], f"compared with calibration {first['id']}")
        self.assertEqual(first["baseline"], "first calibration of this judge")

    def test_changed_labels_start_a_new_baseline_without_drift(self):
        calibrate(self.labels(4, 4), store=self.store)
        self.flip("p0", "p1", "p2", "p3")
        record = calibrate(self.labels(4, 5), store=self.store)
        self.assertEqual((record["tpr"], record["status"], record["problems"]), (0.0, "passed", []))
        self.assertIn("this run is the new baseline", record["baseline"])
        self.assertEqual(Store(self.store).list("alerts"), [])

    def test_drop_beyond_tolerance_is_drift(self):
        calibrate(self.labels(10, 10), store=self.store)
        self.flip("p0", "p1")
        record = calibrate(self.labels(10, 10), store=self.store)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["problems"], ["drift: tpr fell from 100% to 80% with the same judge and labels "
                                              "(tolerance 10%)"])

    def test_rising_rates_are_not_drift(self):
        self.flip("p0", "p1", "p2", "n0", "n1", "n2")
        calibrate(self.labels(4, 4), store=self.store)
        self.flip()
        self.assertEqual(calibrate(self.labels(4, 4), store=self.store)["problems"], [])

    def test_drop_exactly_at_tolerance_is_not_drift(self):
        self.flip("p0", "p1")
        calibrate(self.labels(10, 10), store=self.store)  # tpr 80%
        self.flip("p0", "p1", "p2")
        record = calibrate(self.labels(10, 10), store=self.store)  # tpr 70%: a 10-point drop
        self.assertEqual((record["tpr"], record["problems"], record["status"]), (0.7, [], "passed"))

    def test_tolerance_is_checked_for_each_rate(self):
        calibrate(self.labels(10, 10), store=self.store)
        self.flip("n0", "n1")
        only_tnr = calibrate(self.labels(10, 10), store=self.store)
        self.assertEqual(len(only_tnr["problems"]), 1)
        self.assertIn("drift: tnr fell from 100% to 80%", only_tnr["problems"][0])
        self.flip("n0", "n1", "n2", "n3", "p0", "p1", "p2", "p3")
        both = calibrate(self.labels(10, 10), store=self.store, tolerance=0.3)
        self.assertEqual(len(both["problems"]), 1)
        self.assertIn("drift: tpr fell from 100% to 60%", both["problems"][0])

    def test_min_tpr_gate(self):
        self.flip("p0")
        self.assertEqual(calibrate(self.labels(4, 4), store=self.store, min_tpr=0.75)["status"], "passed")
        record = calibrate(self.labels(4, 4), store=self.store, min_tpr=0.8)
        self.assertEqual(record["problems"], ["true-positive rate 75% below required 80%"])

    def test_min_tnr_gate(self):
        self.flip("n0")
        self.assertEqual(calibrate(self.labels(4, 4), store=self.store, min_tnr=0.75)["status"], "passed")
        record = calibrate(self.labels(4, 4), store=self.store, min_tpr=1.0, min_tnr=0.8)
        self.assertEqual(record["problems"], ["true-negative rate 75% below required 80%"])

    def test_problems_open_an_alert_tied_to_the_failed_calibration(self):
        calibrate(self.labels(), store=self.store)
        self.assertEqual(Store(self.store).list("alerts"), [])
        self.flip("n0")
        record = calibrate(self.labels(), store=self.store, min_tnr=0.9)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(len(record["problems"]), 2)  # gate and drift together
        (alert,) = Store(self.store).list("alerts")
        self.assertEqual((alert["name"], alert["status"], alert["calibration_id"]), ("judge", "open", record["id"]))
        self.assertEqual(alert["reason"], "Judge calibration: " + "; ".join(record["problems"]))
        self.assertEqual(Store(self.store).get("calibrations", record["id"])["status"], "failed")

    def test_history_lists_calibrations_and_judges_do_not_compare(self):
        calibrate(self.labels(), store=self.store)
        self.flip("p0", "p1")
        other = calibrate(self.labels(judge={**self.judge, "id": "other-judge"}), store=self.store)
        self.assertEqual((other["baseline"], other["problems"]), ("first calibration of this judge", []))
        again = calibrate(self.labels(), store=self.store)
        self.assertTrue(again["problems"])  # compared with the first "judge" run, not "other-judge"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["history", "--kind", "calibrations", "--store", str(self.store)]), 0)
        self.assertEqual([c["name"] for c in json.loads(out.getvalue())], ["judge", "other-judge", "judge"])

    def test_cli_reports_rates_and_exits_zero(self):
        self.flip("p0")
        code, out = self.run_cli(self.labels(4, 4))
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "True-positive rate (judge passes good outputs): 75% of 4 (95% CI 30%-95%)")
        self.assertEqual(lines[1], "True-negative rate (judge fails bad outputs): 100% of 4 (95% CI 51%-100%)")
        self.assertEqual(lines[2], "  - p0: human pass, judge failed")
        self.assertRegex(lines[3], r"^Pinned judge [0-9a-f]{12}; first calibration of this judge$")
        self.assertIn("Keep this judge advisory", lines[4])
        self.assertNotIn("ALARM", out)

    def test_cli_exits_one_on_alarm_and_reports_errors(self):
        rows = examples(2, 2)
        rows[0]["observation"]["output"] = "crash"
        code, out = self.run_cli(self.write({"judge": self.judge, "examples": rows}), "--min-tpr", "0.9")
        self.assertEqual(code, 1)
        self.assertIn("Judge errors: 1 (counted as disagreements)", out)
        self.assertIn("ALARM: true-positive rate 50% below required 90%", out)
        self.assertNotIn("Keep this judge advisory", out)

    def test_cli_exits_two_on_invalid_labels(self):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = main(["calibrate", str(self.write({"judge": self.judge, "examples": examples(2, 0)})),
                         "--store", str(self.store)])
        self.assertEqual(code, 2)
        self.assertIn("evals: Label both outcomes", err.getvalue())
        self.assertEqual(self.run_cli(self.root / "missing.json")[0], 2)

    def test_cli_tolerance_flag(self):
        stores = self.root / "loose.db", self.root / "strict.db"
        for store in stores:
            self.flip()
            self.store = store
            self.assertEqual(self.run_cli(self.labels(10, 10))[0], 0)
        self.flip("p0", "p1")
        self.store = stores[0]
        self.assertEqual(self.run_cli(self.labels(10, 10), "--tolerance", "0.25")[0], 0)
        self.store = stores[1]
        code, out = self.run_cli(self.labels(10, 10))
        self.assertEqual(code, 1)
        self.assertIn("ALARM: drift: tpr fell from 100% to 80%", out)

    def test_deterministic_contains_judge(self):
        judge = {"id": "says-thanks", "type": "contains", "expected": "thanks"}
        rows = [{"id": "a", "observation": {"output": "thanks!"}, "label": "pass"},
                {"id": "b", "observation": {"output": "no"}, "label": "pass"},
                {"id": "c", "observation": {"output": "go away"}, "label": "fail"},
                {"id": "d", "observation": {}, "label": "fail"}]
        record = calibrate(self.write({"judge": judge, "examples": rows}), store=self.store)
        self.assertEqual((record["tpr"], record["tnr"], record["errors"]), (0.5, 0.5, 1))
        self.assertEqual([r["id"] for r in record["disagreements"]], ["b", "d"])
        again = calibrate(self.write({"judge": judge, "examples": rows}), store=self.store)
        self.assertEqual((again["judge_fingerprint"], again["problems"]), (record["judge_fingerprint"], []))

    def test_rejects_tolerance_and_minimums_outside_zero_to_one(self):
        path = self.labels()
        for options in ({"tolerance": -0.1}, {"tolerance": 1.5}, {"min_tpr": 1.2}, {"min_tnr": -1},
                        {"min_tpr": float("nan")}):
            with self.subTest(options), self.assertRaisesRegex(ValueError, "between 0 and 1"):
                calibrate(path, store=self.store, **options)
        self.assertEqual(Store(self.store).list("calibrations"), [])


if __name__ == "__main__":
    unittest.main()
