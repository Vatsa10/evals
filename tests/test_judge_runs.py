import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from evals.calibration import calibrate
from evals.cli import main
from evals.reporting import validate_report
from evals.storage import Store

APP = "def evaluate(request):\n    return {'output': 'thanks for waiting', 'tools': []}\n"
JUDGE = ("def evaluate(r):\n    good = 'thanks' in r['observation']['output'] and 'away' not in r['observation']['output']\n"
         "    return {'score': float(good), 'reason': 'polite' if good else 'rude'}\n")


class JudgeCalibrationInRunsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(APP)
        (self.root / "judge.py").write_text(JUDGE)
        self.store = self.root / "evals.db"
        self.judge = {"id": "polite-judge", "type": "custom", "adapter": {"type": "python", "path": "judge.py"}}

    def tearDown(self):
        self.tmp.cleanup()

    def run_suite(self, advisory, extra=()):
        judge = dict(self.judge, advisory=True) if advisory else self.judge
        suite = {"schema_version": 1, "name": "support", "mode": "live",
                 "target": {"type": "python", "path": "app.py", "function": "evaluate", "timeout_seconds": 10},
                 "cases": [{"id": "greet", "input": {"message": "hi"},
                            "graders": [{"id": "has-thanks", "type": "contains", "expected": "thanks"}, judge]}]}
        (self.root / "suite.json").write_text(json.dumps(suite))
        out, report = io.StringIO(), self.root / "report.json"
        with contextlib.redirect_stdout(out):
            code = main(["run", str(self.root / "suite.json"), "--store", str(self.store),
                         "--output", str(report), "--trials", "2", *extra])
        return code, out.getvalue(), json.loads(report.read_text())

    def calibrate(self, bad_examples):
        examples = [{"id": f"g{i}", "observation": {"output": f"thanks {i}"}, "label": "pass"} for i in range(4)]
        examples += [{"id": f"b{i}", "observation": {"output": f"go away {i}"}, "label": "fail"} for i in range(4)]
        # "thanks" with no "away": the judge passes these, so each one lowers TNR.
        examples += [{"id": f"t{i}", "observation": {"output": f"thanks, whatever {i}"}, "label": "fail"}
                     for i in range(bad_examples)]
        (self.root / "labels.json").write_text(json.dumps({"judge": self.judge, "examples": examples}))
        return calibrate(self.root / "labels.json", store=self.store)

    def test_uncalibrated_advisory_judge_is_named_without_warning(self):
        code, out, report = self.run_suite(advisory=True)
        self.assertEqual(code, 0)
        self.assertIn("Judge polite-judge: 2/2 passed; never calibrated: run evals calibrate", out)
        self.assertNotIn("Warning", out)
        [info] = report["judge_calibration"]
        self.assertEqual((info["grader_id"], info["advisory"], info["calibration"]), ("polite-judge", True, None))
        self.assertNotIn("judge_calibration", report["summary"])
        validate_report(report)

    def test_calibrated_judge_shows_rates_and_detects_change(self):
        record = self.calibrate(bad_examples=0)
        code, out, report = self.run_suite(advisory=True)  # the advisory flag does not change the fingerprint
        self.assertEqual(code, 0)
        self.assertIn(f"Judge polite-judge: 2/2 passed; calibrated TPR 100% TNR 100% ({record['created_at'][:10]})", out)
        self.assertNotIn("changed since calibration", out)
        self.assertEqual(report["judge_calibration"][0]["calibration"]["id"], record["id"])
        (self.root / "judge.py").write_text(JUDGE + "# tweaked prompt\n")
        _, out, report = self.run_suite(advisory=True)
        self.assertIn("TNR 100%", out)
        self.assertIn("; judge changed since calibration", out)
        self.assertTrue(report["judge_calibration"][0]["changed"])

    def test_latest_calibration_wins(self):
        self.calibrate(bad_examples=0)
        latest = self.calibrate(bad_examples=4)  # TNR 4/8
        _, out, report = self.run_suite(advisory=True)
        self.assertIn("calibrated TPR 100% TNR 50%", out)
        self.assertEqual(report["judge_calibration"][0]["calibration"]["id"], latest["id"])

    def test_gating_judge_warns_but_keeps_verdict(self):
        code, out, _ = self.run_suite(advisory=False)
        self.assertEqual(code, 0)
        self.assertIn('Warning: gating judge polite-judge was never calibrated; set "advisory": true', out)
        self.calibrate(bad_examples=4)
        code, out, _ = self.run_suite(advisory=False, extra=["--min-reliability", "1.0"])
        self.assertEqual(code, 0)
        self.assertIn('Warning: gating judge polite-judge calibrated below 80% TPR or TNR; set "advisory": true', out)
        self.assertIn("-> PASS", out)
        self.calibrate(bad_examples=0)
        _, out, _ = self.run_suite(advisory=False)
        self.assertNotIn("Warning", out)

    def test_suite_without_judges_has_no_calibration_key(self):
        (self.root / "suite.json").write_text(json.dumps({
            "schema_version": 1, "name": "plain", "mode": "live",
            "target": {"type": "python", "path": "app.py", "function": "evaluate", "timeout_seconds": 10},
            "cases": [{"id": "greet", "input": {"message": "hi"},
                       "graders": [{"id": "has-thanks", "type": "contains", "expected": "thanks"}]}]}))
        out, report = io.StringIO(), self.root / "plain.json"
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["run", str(self.root / "suite.json"), "--store", str(self.store),
                                   "--output", str(report)]), 0)
        self.assertNotIn("Judge", out.getvalue())
        result = json.loads(report.read_text())
        self.assertNotIn("judge_calibration", result)
        validate_report(result)
        self.assertEqual(Store(self.store).counts()["calibrations"], 0)


if __name__ == "__main__":
    unittest.main()
