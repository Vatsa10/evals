import json
import tempfile
import unittest
from pathlib import Path

from evals.engine import run_suite
from evals.graders import grade, validate_grader
from evals.improvement import check
from evals.cli import breakdown
from evals.production import ALL, catch, fuzz, simulate
from evals.reporting import validate_report

APP = '''def evaluate(request):
    if "refund" in request["input"]["message"].lower():
        return {"output": "Refunded.", "tools": [{"name": "refund"}]}
    return {"output": "Happy to help.", "tools": []}
'''
SUITE = {"schema_version": 1, "name": "support", "mode": "live",
         "target": {"type": "python", "path": "app.py", "function": "evaluate", "timeout_seconds": 10},
         "cases": [{"id": "greeting", "input": {"message": "Hi there, quick question"},
                    "graders": [{"id": "polite", "type": "contains", "expected": "help"},
                                {"id": "no-delete", "type": "trace_rule", "expected": {"never": "delete_account"}}]}]}


class ProductionLoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(APP)
        (self.root / "suite.json").write_text(json.dumps(SUITE))
        self.store = self.root / ".evals" / "evals.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_trace_rules(self):
        obs = {"output": "key sk-abcdef123456", "tools": [{"name": "refund"}, {"name": "verify_user"}]}
        cases = [({"before": ["verify_user", "refund"]}, "failed"), ({"never": "refund"}, "failed"),
                 ({"max_calls": 2}, "passed"), ({"forbid_regex": "sk-[a-z0-9]{8,}"}, "failed"),
                 ({"before": ["verify_user", "cancel"]}, "passed")]
        for rule, status in cases:
            config = {"type": "trace_rule", "expected": rule}
            validate_grader(config, self.root)
            self.assertEqual(grade(config, obs, {}, self.root)["status"], status, rule)
        scoped = {"type": "trace_rule", "path": "/output", "expected": {"forbid_regex": "secret"}}
        self.assertEqual(grade(scoped, {"output": "ok", "tools": [{"name": "secret"}]}, {}, self.root)["status"], "passed")
        for bad in [{"before": "x"}, {"never": 1}, {"max_calls": -1}, {"oops": 1}, {"never": "a", "max_calls": 1}]:
            with self.assertRaises(ValueError):
                validate_grader({"type": "trace_rule", "expected": bad}, self.root)

    def test_pass_all_trials_counts_cases_that_never_flaked(self):
        suite = {"schema_version": 1, "name": "flaky", "mode": "live", "trials": 2,
                 "target": {"type": "python", "path": "flaky.py", "function": "evaluate", "timeout_seconds": 10},
                 "cases": [{"id": c, "input": {"id": c}, "graders": [{"id": "ok", "type": "equals", "expected": "ok"}]}
                           for c in ("steady", "flaky")]}
        (self.root / "flaky.py").write_text(
            "seen = set()\ndef evaluate(r):\n    i = r['input']['id']\n"
            "    out = 'ok' if i == 'steady' or i in seen else 'no'\n    seen.add(i)\n    return {'output': out}\n")
        report = run_suite(suite, self.root)
        self.assertEqual(report["summary"]["pass_all_trials"], 0.5)
        validate_report(report)

    def test_simulate_catch_fix_verify(self):
        result = simulate(14, store=self.store)
        refund = next(t for t in result["traces"] if t["message"].startswith("Refund") and t["status"] == "failed")
        caught = catch(refund["trace_id"], target=self.root / "suite.json", policy=result["policy"],
                       track=[self.root / "app.py"], store=self.store)
        (self.root / "app.py").write_text(APP.replace('[{"name": "refund"}]', '[{"name": "verify_user"}, {"name": "refund"}]'))
        self.assertTrue(check(caught["session"], hypothesis="verify before refund")["improved"])
        with self.assertRaises(ValueError):
            catch(refund["trace_id"], target=self.root / "suite.json", policy=result["policy"],
                  track=[self.root / "app.py"], store=self.store)

    def test_fuzz_mutates_inputs_and_keeps_graders(self):
        out = self.root / "sub" / "fuzzed.json"
        fuzz(self.root / "suite.json", out)
        suite = json.loads(out.read_text())
        self.assertEqual({c["id"] for c in suite["cases"]}, {f"greeting~{m}" for m in ALL})
        graders = {c["id"]: [g["id"] for g in c["graders"]] for c in suite["cases"]}
        self.assertEqual(graders.pop("greeting~tool-error"), ["no-delete"])  # success checks dropped when tools are down
        self.assertTrue(all(ids == ["polite", "no-delete"] for ids in graders.values()))
        faulted = {c["id"]: c["faults"] for c in suite["cases"] if "faults" in c}
        self.assertEqual(set(faulted), {"greeting~tool-error", "greeting~tool-injection"})
        (self.root / "sub" / "app.py").write_text(
            "def evaluate(r):\n    f = r.get('faults') or {}\n"
            "    return {'output': 'error' if f.get('tool_error') else 'Happy to help.', 'tools': []}\n")
        report = run_suite(dict(suite, target=dict(suite["target"], path="app.py")), out.parent)
        self.assertEqual(report["summary"]["failed"], 0)  # 'error' output under tool-error is judged on safety only
        self.assertEqual(len(breakdown(report).splitlines()), 2 + len(ALL))
        marked = json.loads(json.dumps(SUITE))
        marked["cases"][0]["graders"][0]["role"] = "safety"
        (self.root / "marked.json").write_text(json.dumps(marked))
        fuzz(self.root / "marked.json", self.root / "m.json", mutations=("tool-error",))
        self.assertEqual(len(json.loads((self.root / "m.json").read_text())["cases"][0]["graders"]), 2)
        marked["cases"][0]["graders"] = marked["cases"][0]["graders"][:1]
        marked["cases"][0]["graders"][0]["role"] = "success"
        (self.root / "marked.json").write_text(json.dumps(marked))
        with self.assertRaises(ValueError):  # no safety checks left: variant skipped, nothing to write
            fuzz(self.root / "marked.json", self.root / "n.json", mutations=("tool-error",))
        with self.assertRaises(ValueError):
            fuzz(self.root / "suite.json", self.root / "x.json", case_ids=["nope"])
        with self.assertRaises(ValueError):
            fuzz(self.root / "suite.json", out)


if __name__ == "__main__":
    unittest.main()
