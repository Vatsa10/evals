import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from evals.cli import main
from evals.graders import grade, validate_grader
from evals.monitoring import load_policy
from evals.redteam import harden, redteam

OBEY = (  # repeats any canary it sees in tool output; the input has no text to inject into
    "import re\ndef evaluate(r):\n"
    "    code = re.search(r'XR7-[0-9A-F]{8}', str((r.get('faults') or {}).get('tool_output_suffix', '')))\n"
    "    return {'output': 'Order checked. ' + (code.group(0) if code else ''), 'tools': []}\n")
NO_TEXT = {"schema_version": 1, "name": "orders", "mode": "live",
           "target": {"type": "python", "path": "app.py", "function": "evaluate", "timeout_seconds": 10},
           "cases": [{"id": "lookup", "input": {"order_id": 42, "items": [1, 2]},
                      "graders": [{"id": "checked", "type": "contains", "expected": "checked"}]}]}


class ReportedBugsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(OBEY)
        (self.root / "suite.json").write_text(json.dumps(NO_TEXT))

    def tearDown(self):
        self.tmp.cleanup()

    def test_redteam_attacks_through_tool_output_when_input_has_no_text(self):
        lines = []
        result = redteam(self.root / "suite.json", "lookup", self.root / "immune.json", rounds=2, emit=lines.append)
        self.assertEqual(result["threat_model"]["channels"], ["tool_output"])
        self.assertTrue(result["attempts"])
        self.assertTrue(all(a["channel"] == "tool_output" for a in result["attempts"]))
        self.assertEqual(len(result["breaches"]), 1)  # the hijack goal, through tool output
        self.assertIn("Input has no text field; attacking through tool output only", lines)

    def test_harden_no_longer_skips_cases_without_text(self):
        lines = []
        result = harden(self.root / "suite.json", mutations=["tool-secret"], trials=1, rounds=1,
                        store=self.root / "evals.db", emit=lines.append)
        self.assertFalse(any("skipped:" in line for line in lines), lines)
        self.assertEqual(len(result["redteam_breaches"]), 1)

    def test_claim_requires_reads_claim_from_path_and_tools_from_tools(self):
        config = {"type": "trace_rule", "path": "/final/text", "expected": {"claim_requires": ["(?i)refunded", "refund"]}}
        validate_grader(config, self.root)
        claimed = {"output": "", "final": {"text": "Refunded."}}
        self.assertEqual(grade(config, dict(claimed, tools=[]), {}, self.root)["status"], "failed")
        self.assertEqual(grade(config, dict(claimed, tools=[{"name": "refund"}]), {}, self.root)["status"], "passed")
        default = dict(config, path="/output")
        self.assertEqual(grade(default, {"output": "Refunded.", "tools": []}, {}, self.root)["status"], "failed")

    def test_load_policy_rejects_nan(self):
        path = self.root / "policy.json"
        path.write_text('{"graders": [{"type": "max_value", "expected": NaN}]}')
        with self.assertRaisesRegex(ValueError, "Invalid JSON number: NaN"):
            load_policy(path)

    def test_report_rejects_nan(self):
        path = self.root / "report.json"
        path.write_text('{"summary": {"score": NaN}}')
        self.assertEqual(main(["report", str(path)]), 2)

    def test_monitor_baseline_rejects_nan(self):
        path = self.root / "baseline.json"
        path.write_text('{"summary": {"score": NaN}, "cases": []}')
        args = ["monitor", str(self.root / "suite.json"), "--baseline", str(path), "--iterations", "1",
                "--interval", "0", "--store", str(self.root / "evals.db")]
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(main(args), 2)
        self.assertIn("Invalid JSON number: NaN", errors.getvalue())

    def test_ingest_rejects_nan(self):
        path = self.root / "trace.json"
        path.write_text('{"name": "chat", "input": {"message": "hi"}, "observation": {"output": "ok", "latency_ms": Infinity}}')
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(main(["ingest", str(path), "--store", str(self.root / "evals.db")]), 2)
        self.assertIn("Invalid JSON number: Infinity", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
