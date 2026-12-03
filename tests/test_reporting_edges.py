from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from evals.engine import run_suite
from evals.reporting import compare_shared_reports, summarize_report, validate_metadata


class ReportingEdgeTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "app.py").write_text('def evaluate(request):\n    return {"output": "correct"}\n')

    def suite(self):
        return {"schema_version": 1, "name": "application", "mode": "recorded",
                "coverage_categories": ["tools", "llm"], "cases": [
                    {"id": "answer", "category": "llm", "input": "question", "observation": {"output": "correct"},
                     "graders": [{"id": "correct", "type": "equals", "expected": "correct"}]},
                    {"id": "plain", "input": "other", "observation": {"output": "wrong"},
                     "graders": [{"id": "correct", "type": "equals", "expected": "correct"},
                                 {"id": "length", "type": "contains", "expected": "wr"}]}]}

    def report(self, suite=None):
        return run_suite(suite or self.suite(), self.root)

    def assertRejected(self, report, message):
        with self.assertRaisesRegex(ValueError, message):
            summarize_report(report)

    def test_accepts_report_written_before_pass_all_trials(self):
        report = self.report()
        del report["summary"]["pass_all_trials"]
        self.assertNotIn("pass_all_trials", summarize_report(report)["summary"])

    def test_rejects_tampered_pass_all_trials_and_success_rate(self):
        for key, value in (("pass_all_trials", 1.0), ("success_rate", 1.0), ("success_rate", True)):
            report = self.report()
            report["summary"][key] = value
            with self.subTest(key=key, value=value):
                self.assertRejected(report, "summary disagrees with trial evidence")

    def test_rejects_summary_with_extra_fields(self):
        report = self.report()
        report["summary"]["bonus"] = 1
        self.assertRejected(report, "summary disagrees")

    def test_rejects_tampered_case_error_count(self):
        report = self.report()
        report["cases"][1]["errors"] = 1
        self.assertRejected(report, "Case summary disagrees")

    def test_rejects_passing_trial_without_grader_evidence(self):
        report = self.report()
        report["trials"][0]["graders"] = []
        self.assertRejected(report, "require grader evidence")

    def test_rejects_cases_that_do_not_match_trials(self):
        report = self.report()
        report["cases"][0]["id"] = "ghost"
        self.assertRejected(report, "cases and trials disagree")
        report = self.report()
        report["cases"].append(deepcopy(report["cases"][0]))
        self.assertRejected(report, "cases and trials disagree")

    def test_rejects_unsupported_schema_mode_and_empty_trials(self):
        for change, message in (({"schema_version": True}, "Unsupported report schema"),
                                ({"mode": "replay"}, "live/recorded mode"),
                                ({"trials": []}, "nonempty trials")):
            with self.subTest(change=change):
                self.assertRejected(self.report() | change, message)

    def test_rejects_out_of_range_grader_score(self):
        for score in (1.5, -0.1, "1"):
            report = self.report()
            report["trials"][0]["graders"][0]["score"] = score
            with self.subTest(score=score):
                self.assertRejected(report, "Invalid grader score")

    def test_rejects_provenance_execution_that_disagrees_with_mode(self):
        report = self.report()
        report["provenance"]["execution"] = "adapter_run"
        self.assertRejected(report, "execution disagrees with report mode")

    def test_rejects_non_string_adapter_reported_metadata(self):
        report = self.report()
        report["provenance"]["adapter_reported"]["model_ids"] = [7]
        self.assertRejected(report, "adapter-reported model metadata")

    def test_summary_lists_untested_categories_sorted_with_null_rate(self):
        result = summarize_report(self.report())
        self.assertEqual([(c["category"], c["status"], c["cases"], c["success_rate"]) for c in result["coverage"]],
                         [("llm", "tested", 1, 1.0), ("tools", "untested", 0, None), ("uncategorized", "tested", 1, 0.0)])

    def test_summary_rows_name_failed_graders(self):
        rows = {r["id"]: r for r in summarize_report(self.report())["cases"]}
        self.assertEqual((rows["answer"]["status"], rows["answer"]["failed_graders"]), ("passed", []))
        self.assertEqual((rows["plain"]["status"], rows["plain"]["failed_graders"]), ("failed", ["correct"]))

    def test_live_suite_rejects_non_measured_provenance(self):
        suite = self.suite()
        suite.update(mode="live", target={"type": "python", "path": "app.py"},
                     provenance={"kind": "recorded"})
        with self.assertRaisesRegex(ValueError, "Live adapter execution has measured provenance"):
            validate_metadata(suite)

    def test_provenance_ignores_malformed_adapter_metadata(self):
        suite = self.suite()
        suite.update(mode="live", target={"type": "python", "path": "app.py"})
        for case in suite["cases"]:
            del case["observation"]
        metadata = iter(["not a dict", {"provider": "", "model_ids": ["m1", 3, ""], "model_mode": 5}])
        report = run_suite(suite, self.root, target_invoker=lambda p: {"output": "correct", "metadata": next(metadata)})
        self.assertEqual(report["provenance"]["adapter_reported"], {"providers": [], "model_ids": ["m1"], "model_modes": []})
        self.assertEqual(report["provenance"]["kind"], "measured")

    def test_shared_comparison_of_disjoint_reports_has_no_shared_cases(self):
        suite = self.suite()
        suite["cases"] = suite["cases"][:1]
        other = deepcopy(suite)
        other["cases"][0]["id"] = "different"
        result = compare_shared_reports(self.report(suite), self.report(other))
        self.assertEqual((result["shared_cases"], result["baseline_only"], result["candidate_only"]),
                         ([], ["answer"], ["different"]))
        self.assertEqual((result["regressions"], result["candidate_errors"]), ([], 0))
