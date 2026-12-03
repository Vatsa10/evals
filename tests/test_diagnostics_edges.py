import unittest

from evals.diagnostics import diagnose_report


def report(*trials):
    return {"suite": "agent", "summary": {"total": len(trials)}, "trials": list(trials)}


class DiagnosticsEdgeTests(unittest.TestCase):
    def test_crashed_trial_without_observation_keeps_its_error(self):
        diagnosis = diagnose_report(report(
            {"case_id": "crash", "trial": 2, "status": "error", "graders": [], "error": "RuntimeError: boom"}))
        failure = diagnosis["failures"][0]
        self.assertEqual(failure["error"], "RuntimeError: boom")
        self.assertEqual((failure["span_count"], failure["trace_id"]), (0, None))
        self.assertEqual((failure["failed_graders"], failure["error_spans"], failure["trace_issues"]), ([], [], []))
        self.assertEqual(diagnosis["components"], [])

    def test_missing_evidence_grader_is_listed_and_passing_graders_are_not(self):
        missing = {"id": "cites", "status": "missing_evidence", "reason": "Missing evidence at /retrieval_context"}
        diagnosis = diagnose_report(report(
            {"case_id": "rag", "trial": 1, "status": "error", "observation": {"output": "x"},
             "graders": [{"id": "answer", "status": "passed"}, missing]}))
        self.assertEqual(diagnosis["failures"][0]["failed_graders"], [missing])
        self.assertEqual(diagnosis["failures"][0]["status"], "error")
        self.assertIsNone(diagnosis["failures"][0]["error"])

    def test_passed_trials_count_components_and_bad_spans_are_flagged(self):
        spans = [{"id": "a", "kind": "tool", "name": "search"}, {"id": "b", "parent_id": "a"}, "junk",
                 {"id": "c", "kind": "llm", "name": "chat", "status": "error", "error": "429", "extra": "dropped"}]
        diagnosis = diagnose_report(report(
            {"case_id": "ok", "trial": 1, "status": "passed", "graders": [],
             "observation": {"trace": [{"kind": "tool", "name": "search"}]}},
            {"case_id": "bad", "trial": 1, "status": "failed", "graders": [],
             "observation": {"trace_id": "t1", "trace": spans}}))
        self.assertEqual([f["case_id"] for f in diagnosis["failures"]], ["bad"])
        failure = diagnosis["failures"][0]
        self.assertEqual((failure["trace_id"], failure["span_count"]), ("t1", 4))
        self.assertEqual(failure["trace_issues"], ["Span is not an object"])
        self.assertEqual(failure["error_spans"], [{"id": "c", "parent_id": None, "name": "chat", "kind": "llm", "error": "429"}])
        self.assertEqual(diagnosis["components"], [
            {"kind": "custom", "name": "unnamed", "calls": 1},
            {"kind": "llm", "name": "chat", "calls": 1},
            {"kind": "tool", "name": "search", "calls": 2}])


if __name__ == "__main__":
    unittest.main()
