import json
from pathlib import Path
import tempfile
import unittest

from evals.monitoring import alert_for_run, load_policy, monitor, record_trace, save_run
from evals.storage import Store


class MonitoringEdgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.store = Store(self.root / "history.db")
        self.policy = {"name": "format", "graders": [{"type": "json_valid"}]}

    def alerts(self):
        return self.store.list("alerts")

    def test_trace_requires_object_with_nonempty_name(self):
        for record in ([], "trace", {"observation": {}}, {"name": "", "observation": {}}, {"name": 3, "observation": {}}):
            with self.subTest(record=record):
                with self.assertRaisesRegex(ValueError, "Trace requires a nonempty name"):
                    record_trace(record, self.store)
        self.assertEqual(self.store.counts()["traces"], 0)

    def test_trace_thread_id_must_be_string_or_null(self):
        with self.assertRaisesRegex(ValueError, "thread_id must be a string"):
            record_trace({"name": "t", "thread_id": 5, "observation": {}}, self.store)
        receipt = record_trace({"name": "t", "thread_id": None, "input": "q", "observation": {"output": "a"}}, self.store)
        self.assertIsNone(self.store.get("traces", receipt["trace_id"])["thread_id"])

    def test_trace_identity_and_timestamps_must_be_nonempty_strings(self):
        for key in ("id", "created_at", "started_at", "finished_at", "status"):
            for value in ("", 1):
                with self.subTest(key=key, value=value):
                    with self.assertRaisesRegex(ValueError, f"Trace {key} must be a nonempty string"):
                        record_trace({"name": "t", key: value, "observation": {}}, self.store)
        self.assertEqual(self.store.counts(), {"alerts": 0, "calibrations": 0, "runs": 0, "traces": 0})

    def test_trace_requires_valid_observation(self):
        for observation in (None, [], {"output": 1}, {"tools": {}}):
            with self.subTest(observation=observation):
                with self.assertRaises(ValueError):
                    record_trace({"name": "t", "observation": observation}, self.store)

    def test_duplicate_trace_id_is_rejected(self):
        record = {"id": "fixed", "name": "t", "input": "q", "observation": {"output": "a"}}
        record_trace(record, self.store)
        with self.assertRaisesRegex(ValueError, "Duplicate traces record: fixed"):
            record_trace(record, self.store)

    def test_complete_capture_raises_no_alert(self):
        record_trace({"name": "t", "input": "q", "observation": {"output": "a"}}, self.store)
        self.assertEqual(self.alerts(), [])

    def test_incomplete_capture_missing_input_only(self):
        receipt = record_trace({"name": "t", "input": "", "observation": {"output": "a"}}, self.store)
        [alert] = self.alerts()
        self.assertEqual(alert["trace_id"], receipt["trace_id"])
        self.assertEqual(alert["reason"], "Incomplete capture: missing input; this trace cannot become a test")

    def test_incomplete_capture_missing_output_only(self):
        record_trace({"name": "t", "input": {"q": 1}, "observation": {"output": ""}}, self.store)
        [alert] = self.alerts()
        self.assertTrue(alert["reason"].startswith("Incomplete capture: missing output;"))

    def test_incomplete_capture_missing_input_and_output(self):
        record_trace({"name": "t", "input": [], "observation": {}}, self.store)
        [alert] = self.alerts()
        self.assertTrue(alert["reason"].startswith("Incomplete capture: missing input and output;"))
        self.assertEqual(alert["status"], "open")

    def test_errored_trace_raises_only_the_error_alert(self):
        record_trace({"name": "t", "status": "error", "error": "RuntimeError: boom", "observation": {}}, self.store)
        [alert] = self.alerts()
        self.assertEqual(alert["reason"], "RuntimeError: boom")

    def test_errored_trace_without_message_uses_default_reason(self):
        record_trace({"name": "t", "status": "error", "input": "q", "observation": {"output": "a"}}, self.store)
        self.assertEqual([a["reason"] for a in self.alerts()], ["Request failed"])

    def test_policy_grades_ingested_trace_and_links_run(self):
        receipt = record_trace({"name": "t", "thread_id": "conv", "input": "q", "observation": {"output": "{}"}},
                               self.store, self.policy)
        run = self.store.get("runs", receipt["run_id"])
        self.assertEqual((run["trace_id"], run["thread_id"], run["status"]), (receipt["trace_id"], "conv", "passed"))
        self.assertEqual(run["suite"], "format")
        self.assertEqual(run["trials"][0]["case_id"], receipt["trace_id"])
        self.assertEqual(self.alerts(), [])

    def test_failed_policy_run_is_saved_as_failed_with_run_alert(self):
        receipt = record_trace({"name": "t", "input": "q", "observation": {"output": "nope"}}, self.store, self.policy)
        self.assertEqual(self.store.get("runs", receipt["run_id"])["status"], "failed")
        [alert] = self.alerts()
        self.assertEqual(alert["run_id"], receipt["run_id"])

    def test_invalid_policy_grader_is_rejected_before_storing(self):
        with self.assertRaisesRegex(ValueError, "Unknown grader type"):
            record_trace({"name": "t", "observation": {}}, self.store, {"graders": [{"type": "nope"}]})
        self.assertEqual(self.store.counts()["traces"], 0)

    def test_without_policy_no_run_is_recorded(self):
        receipt = record_trace({"name": "t", "input": "q", "observation": {"output": "a"}}, self.store)
        self.assertIsNone(receipt["run_id"])
        self.assertEqual(self.store.counts()["runs"], 0)

    def test_monitor_rejects_bad_interval(self):
        for interval in (0, -1, float("inf"), float("nan"), True, "1", None):
            with self.subTest(interval=interval):
                with self.assertRaisesRegex(ValueError, "interval must be a positive finite number"):
                    monitor(self.root / "missing.json", self.store, interval=interval, iterations=1)

    def test_monitor_rejects_bad_iterations(self):
        for iterations in (0, -2, 1.0, True, "1"):
            with self.subTest(iterations=iterations):
                with self.assertRaisesRegex(ValueError, "iterations must be a positive integer"):
                    monitor(self.root / "missing.json", self.store, interval=1, iterations=iterations)

    def test_monitor_rejects_recorded_suite(self):
        path = self.root / "suite.json"
        path.write_text(json.dumps({"schema_version": 1, "name": "rec", "mode": "recorded",
                                    "cases": [{"id": "c", "input": "q", "observation": {"output": "a"},
                                               "graders": [{"type": "equals", "expected": "a"}]}]}))
        with self.assertRaisesRegex(ValueError, "requires a live suite"):
            monitor(path, self.store, interval=1, iterations=1, emit=lambda event: None)
        self.assertEqual(self.store.counts()["runs"], 0)

    def test_load_policy_requires_nonempty_graders(self):
        path = self.root / "policy.json"
        for policy in ({"graders": []}, {}, {"graders": {}}, []):
            with self.subTest(policy=policy):
                path.write_text(json.dumps(policy))
                with self.assertRaisesRegex(ValueError, "nonempty graders list"):
                    load_policy(path)

    def test_load_policy_validates_graders_and_returns_its_directory(self):
        path = self.root / "policy.json"
        path.write_text(json.dumps({"graders": [{"type": "contains"}]}))
        with self.assertRaisesRegex(ValueError, "requires expected"):
            load_policy(path)
        path.write_text("﻿" + json.dumps(self.policy), encoding="utf-8")
        self.assertEqual(load_policy(path), (self.policy, self.root.resolve()))

    def test_save_run_status_prefers_error_over_failed(self):
        for summary, status in (({"failed": 1, "error": 1}, "error"), ({"failed": 1, "error": 0}, "failed"),
                                ({"failed": 0, "error": 0}, "passed")):
            with self.subTest(status=status):
                self.assertEqual(save_run(self.store, {"summary": summary})["status"], status)

    def test_alert_for_run_flags_comparison_regressions_only(self):
        report = {"id": "r", "suite": "s", "summary": {"failed": 0, "error": 0}}
        self.assertIsNone(alert_for_run(self.store, report))
        self.assertIsNone(alert_for_run(self.store, report, {"regressions": [], "metric_regressions": []}))
        alert = alert_for_run(self.store, report, {"regressions": [], "metric_regressions": [{"metric": "m"}]})
        self.assertEqual((alert["run_id"], alert["name"]), ("r", "s"))
        self.assertEqual(self.store.counts()["alerts"], 1)


if __name__ == "__main__":
    unittest.main()
