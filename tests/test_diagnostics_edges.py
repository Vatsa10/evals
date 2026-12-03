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


if __name__ == "__main__":
    unittest.main()
