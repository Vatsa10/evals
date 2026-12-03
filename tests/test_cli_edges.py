from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from evals.cli import breakdown, explain_failures, main, reliability, wilson


class CliEdgeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_wilson_bounds_at_extremes_and_large_n(self):
        low, high = wilson(0, 10)
        self.assertEqual(low, 0.0)
        self.assertTrue(0.2 < high < 0.35)
        low, high = wilson(10, 10)
        self.assertEqual(high, 1.0)
        self.assertTrue(0.65 < low < 0.8)
        low, high = wilson(5000, 10000)
        self.assertLess(high - low, 0.03)
        self.assertTrue(low < 0.5 < high)

    def recorded(self, *cases):
        return {"schema_version": 1, "name": "edges", "mode": "recorded",
                "cases": [{"id": cid, "input": "q", "observation": {"output": out},
                           "graders": [{"type": "equals", "path": path, "expected": "x"}]}
                          for cid, out, path in cases]}

    def test_reliability_single_trial_has_no_flaky_line_but_reports_coverage(self):
        from evals.engine import run_suite
        result = run_suite(self.recorded(("ok", "x", "/output"), ("bad", "y", "/output"),
                                         ("gone", "x", "/missing")), self.root)
        text = reliability(result)
        self.assertTrue(text.startswith("pass^1: 1/3 cases passed every trial"))
        self.assertNotIn("Flaky", text)
        self.assertNotIn("May be broken", text)
        self.assertIn("Coverage: 2/3 grader scores valid", text)
        self.assertNotIn("Advisory", text)

    def test_reliability_counts_crashed_trials_as_attempted(self):
        trial = lambda case, status, graders: {"case_id": case, "trial": 1, "status": status, "graders": graders}
        ok = {"id": "g", "status": "passed"}
        result = {"cases": [{"id": "a", "trials": 1, "passed": 1, "all_trials_passed": True, "category": "general"},
                            {"id": "b", "trials": 1, "passed": 0, "all_trials_passed": False, "category": "general"}],
                  "trials": [trial("a", "passed", [ok]), trial("b", "error", [])]}
        self.assertIn("Coverage: 1/2 grader scores valid (crashed trials count as attempted)", reliability(result))
        result["trials"][1] = trial("b", "passed", [ok])
        self.assertNotIn("Coverage", reliability(result))

    def test_advisory_errors_never_lower_coverage(self):
        graders = [{"id": "gate", "status": "passed"}, {"id": "j1", "status": "passed", "advisory": True},
                   {"id": "j2", "status": "error", "advisory": True}]
        result = {"cases": [{"id": "a", "trials": 1, "passed": 1, "all_trials_passed": True, "category": "general"}],
                  "trials": [{"case_id": "a", "trial": 1, "status": "passed", "graders": graders}]}
        text = reliability(result)
        self.assertIn("Advisory (not gating): 1/2 judge verdicts passed", text)
        self.assertNotIn("Coverage", text)

    def test_breakdown_lists_worst_variant_first_and_is_empty_without_fuzz(self):
        case = lambda cid, category, passed: {"id": cid, "category": category, "passed": passed, "trials": 2,
                                              "all_trials_passed": passed == 2}
        self.assertEqual(breakdown({"cases": [case("a", "general", 0)]}), "")
        text = breakdown({"cases": [case("a", "fuzz:typo", 2), case("b", "fuzz:inject", 0),
                                    case("c", "fuzz:inject", 1), case("d", "fuzz:unicode", 1), case("e", "general", 0)]})
        rows = [line.split()[0] for line in text.splitlines()[2:]]
        self.assertEqual(rows, ["inject", "unicode", "typo"])
        self.assertIn("inject          1/4 trials  0/2 cases reliable", text)
        self.assertIn("typo            2/2 trials  1/1 cases reliable", text)

    def test_explain_failures_limit_more_line_and_all_passed(self):
        passed = {"case_id": "ok", "trial": 1, "status": "passed", "graders": []}
        self.assertTrue(explain_failures({"trials": [passed]}, "r.json").startswith("All cases passed."))
        bad = [{"case_id": f"c{i}", "trial": 1, "status": "failed",
                "graders": [{"id": "g", "status": "failed", "reason": "nope", "evidence": None},
                            {"id": "judge", "status": "failed", "reason": "advisory", "advisory": True}]}
               for i in range(4)]
        bad.append({"case_id": "crash", "trial": 2, "status": "error", "graders": [], "error": "boom"})
        text = explain_failures({"trials": [passed] + bad}, "r.json", limit=2)
        self.assertIn("  - c0 (trial 1, failed): g: nope", text)
        self.assertNotIn("(got", text)
        self.assertNotIn("advisory", text)
        self.assertNotIn("c2", text)
        self.assertIn("  ... and 3 more in the report", text)
        self.assertTrue(text.endswith("Next: evals diagnose r.json  (trace evidence for each failure)"))
        self.assertIn("  - crash (trial 2, error): boom", explain_failures({"trials": bad}, "r.json", limit=5))
        self.assertNotIn("more in the report", explain_failures({"trials": bad}, "r.json", limit=5))

    def test_run_min_reliability_gate_overrides_failure_exit_but_not_errors(self):
        suite = self.root / "suite.json"
        suite.write_text(json.dumps(self.recorded(("ok", "x", "/output"), ("bad", "y", "/output"))))
        code, out, _ = self.cli("run", str(suite))
        self.assertEqual(code, 1)
        self.assertTrue(list((self.root / ".evals" / "runs").glob("*.json")))
        code, out, _ = self.cli("run", str(suite), "--min-reliability", "0.5")
        self.assertEqual(code, 0)
        self.assertIn("Gate: pass^k 50% vs required 50%, 0 errors -> PASS", out)
        code, out, _ = self.cli("run", str(suite), "--min-reliability", "0.6")
        self.assertEqual(code, 1)
        self.assertIn("-> FAIL", out)
        suite.write_text(json.dumps(self.recorded(("ok", "x", "/output"), ("gone", "x", "/missing"))))
        code, out, _ = self.cli("run", str(suite), "--min-reliability", "0")
        self.assertEqual(code, 1)
        self.assertIn("1 errors -> FAIL", out)

    def test_validate_prints_case_count_and_exits_2_on_invalid_or_missing_suite(self):
        suite = self.root / "suite.json"
        suite.write_text(json.dumps(self.recorded(("a", "x", "/output"), ("b", "x", "/output"))))
        self.assertEqual(self.cli("validate", str(suite))[:2], (0, "Valid suite: edges (2 cases)\n"))
        suite.write_text(json.dumps({"schema_version": 1, "name": "edges", "mode": "recorded", "cases": []}))
        code, out, err = self.cli("validate", str(suite))
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("evals: "))
        self.assertEqual(self.cli("validate", str(self.root / "absent.json"))[0], 2)

    def test_report_reads_bom_json_and_summarize_writes_what_it_prints(self):
        suite, report = self.root / "suite.json", self.root / "report.json"
        suite.write_text(json.dumps(self.recorded(("a", "x", "/output"))))
        self.assertEqual(self.cli("run", str(suite), "--output", str(report))[0], 0)
        saved = json.loads(report.read_text())
        bom = self.root / "bom.json"
        bom.write_text(json.dumps(saved), encoding="utf-8-sig")
        code, out, _ = self.cli("report", str(bom))
        self.assertEqual((code, json.loads(out)), (0, saved))
        summary = self.root / "summary.json"
        code, out, _ = self.cli("summarize", str(report), "--output", str(summary))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(summary.read_text()), json.loads(out))
        (self.root / "broken.json").write_text("{not json")
        self.assertEqual(self.cli("report", str(self.root / "broken.json"))[0], 2)

    def test_compare_shared_only_exits_2_when_no_cases_are_shared(self):
        suite, before, after = self.root / "suite.json", self.root / "before.json", self.root / "after.json"
        suite.write_text(json.dumps(self.recorded(("old", "x", "/output"))))
        self.cli("run", str(suite), "--output", str(before))
        suite.write_text(json.dumps(self.recorded(("new", "x", "/output"))))
        self.cli("run", str(suite), "--output", str(after))
        output = self.root / "comparison.json"
        code, out, _ = self.cli("compare", str(before), str(after), "--shared-only", "--output", str(output))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["shared_cases"], [])
        self.assertEqual(json.loads(output.read_text()), json.loads(out))

    def test_history_filters_by_kind_and_bounds_limit(self):
        suite = self.root / "suite.json"
        suite.write_text(json.dumps(self.recorded(("a", "x", "/output"))))
        self.cli("run", str(suite))
        self.cli("run", str(suite))
        code, out, _ = self.cli("history", "--limit", "1")
        self.assertEqual((code, len(json.loads(out))), (0, 1))
        self.assertEqual(len(json.loads(self.cli("history", "--limit", "1000")[1])), 2)
        for kind in ("traces", "alerts", "calibrations"):
            self.assertEqual(self.cli("history", "--kind", kind)[:2], (0, "[]\n"))
        for limit in ("0", "1001", "-1"):
            code, _, err = self.cli("history", "--limit", limit)
            self.assertEqual(code, 2)
            self.assertIn("invalid limit (1..1000)", err)
        with self.assertRaises(SystemExit):
            self.cli("history", "--kind", "secrets")

    def test_export_refuses_overwrite_unknown_trace_and_command_judges(self):
        from evals.monitoring import record_trace
        from evals.storage import Store
        store = self.root / "evals.db"
        trace_id = record_trace({"name": "capture", "observation": {"output": "hi"}}, Store(store))["trace_id"]
        policy, output = self.root / "policy.json", self.root / "captured.json"
        policy.write_text(json.dumps({"graders": [{"id": "judge", "type": "custom",
                                                   "adapter": {"type": "command", "argv": ["{python}", "judge.py"]}}]}))
        export = lambda ident: self.cli("export", ident, "--policy", str(policy), "--output", str(output), "--store", str(store))
        code, _, err = export(trace_id)
        self.assertEqual(code, 2)
        self.assertIn("Export command judges manually", err)
        self.assertFalse(output.exists())
        code, _, err = export("no-such-trace")
        self.assertEqual(code, 2)
        self.assertIn("Trace not found: no-such-trace", err)
        output.write_text("keep me")
        code, _, err = export(trace_id)
        self.assertEqual(code, 2)
        self.assertIn("Refusing to overwrite", err)
        self.assertEqual(output.read_text(), "keep me")

    def test_simulate_prints_counts_failures_and_next_steps(self):
        store = self.root / "evals.db"
        code, out, _ = self.cli("simulate", "--count", "14", "--store", str(store))
        self.assertEqual(code, 0)
        lines = out.splitlines()
        recorded, broke = lines[0].removeprefix("Recorded ").split(" synthetic traces; ")
        self.assertEqual(recorded, "14")
        failed = int(broke.split()[0])
        self.assertGreater(failed, 0)
        self.assertEqual(len([line for line in lines if line.startswith("  - ")]), min(failed, 10))
        self.assertIn("See why: evals history --kind alerts", lines)
        self.assertTrue(lines[-1].startswith("Fix one: evals catch "))
        self.assertIn(str(self.root / "simulated-policy.json"), lines[-1])
        self.assertEqual(self.cli("simulate", "--count", "0", "--store", str(store))[0], 2)

    def test_init_prints_daily_loop_and_refuses_overwrite(self):
        code, out, _ = self.cli("init", "demo")
        self.assertEqual(code, 0)
        suite = Path("demo") / "suite.json"
        self.assertIn(f"Next: evals run {suite}", out)
        self.assertIn("Then, every day:", out)
        self.assertIn(f"evals check {suite}", out)
        self.assertIn(f"evals harden {suite}", out)
        self.assertIn("evals improve start", out)
        (self.root / "demo" / "app.py").write_text("mine")
        code, out, err = self.cli("init", "demo")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Refusing to overwrite", err)
        self.assertEqual((self.root / "demo" / "app.py").read_text(), "mine")


if __name__ == "__main__":
    unittest.main()
