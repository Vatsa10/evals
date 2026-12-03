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


if __name__ == "__main__":
    unittest.main()
