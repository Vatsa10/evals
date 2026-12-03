import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from evals.engine import compare_reports, digest, run_suite, source_digest, validate_observation, validate_suite


class EngineCaseTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        (self.root / "app.py").write_text('def evaluate(request):\n    return {"output": "answer"}\n')

    def recorded(self, observation=None, graders=None):
        return {"schema_version": 1, "name": "test", "mode": "recorded",
                "cases": [{"id": "case", "input": "question",
                           "observation": observation if observation is not None else {"output": "answer"},
                           "graders": graders if graders is not None else [{"type": "equals", "expected": "answer"}]}]}

    def live(self, graders=None):
        suite = self.recorded(graders=graders)
        suite.update(mode="live", target={"type": "python", "path": "app.py"})
        del suite["cases"][0]["observation"]
        return suite

    def assertInvalid(self, suite, message):
        with self.assertRaisesRegex(ValueError, message):
            validate_suite(suite, self.root)

    def test_rejects_missing_or_non_integer_schema_version(self):
        for value in (None, 2, "1", True, 1.0):
            suite = self.recorded()
            suite["schema_version"] = value
            with self.subTest(value=value):
                self.assertInvalid(suite, "schema_version must be 1")
        self.assertInvalid([], "schema_version must be 1")

    def test_rejects_missing_or_blank_name(self):
        for value in (None, "", "   ", 7):
            suite = self.recorded()
            suite["name"] = value
            with self.subTest(value=value):
                self.assertInvalid(suite, "requires a name")

    def test_rejects_unknown_mode(self):
        suite = self.recorded()
        suite["mode"] = "replay"
        self.assertInvalid(suite, "mode must be live or recorded")

    def test_rejects_non_positive_or_non_integer_trials(self):
        for value in (0, -1, 1.5, True, "2"):
            suite = self.live()
            suite["trials"] = value
            with self.subTest(value=value):
                self.assertInvalid(suite, "trials must be a positive integer")

    def test_recorded_suite_rejects_a_target(self):
        suite = self.recorded()
        suite["target"] = {"type": "python", "path": "app.py"}
        self.assertInvalid(suite, "no target")

    def test_live_suite_requires_a_valid_target(self):
        suite = self.live()
        del suite["target"]
        self.assertInvalid(suite, "Adapter must be an object")
        suite["target"] = {"type": "python", "path": "missing.py"}
        self.assertInvalid(suite, "does not exist")

    def test_live_case_rejects_recorded_observation(self):
        suite = self.live()
        suite["cases"][0]["observation"] = {"output": "answer"}
        self.assertInvalid(suite, "Live cases cannot contain a recorded observation")

    def test_rejects_duplicate_case_ids(self):
        suite = self.recorded()
        suite["cases"].append(dict(suite["cases"][0]))
        self.assertInvalid(suite, "Duplicate case id: case")

    def test_rejects_blank_or_non_string_case_id(self):
        for value in ("", "  ", 3, None):
            suite = self.recorded()
            suite["cases"][0]["id"] = value
            with self.subTest(value=value):
                self.assertInvalid(suite, "nonempty string id")

    def test_rejects_case_without_input(self):
        suite = self.recorded()
        del suite["cases"][0]["input"]
        self.assertInvalid(suite, "Case case requires input")

    def test_rejects_case_with_only_advisory_graders(self):
        suite = self.recorded(graders=[{"type": "equals", "expected": "answer", "advisory": True}])
        self.assertInvalid(suite, "at least one non-advisory grader")

    def test_rejects_missing_graders_and_unknown_grader_type(self):
        suite = self.recorded()
        del suite["cases"][0]["graders"]
        self.assertInvalid(suite, "must have at least one grader")
        self.assertInvalid(self.recorded(graders=[{"type": "vibes"}]), "Unknown grader type")

    def test_explicit_grader_id_collides_with_positional_default(self):
        graders = [{"type": "equals", "expected": "answer"}, {"id": "1", "type": "contains", "expected": "ans"}]
        self.assertInvalid(self.recorded(graders=graders), "Invalid or duplicate grader id in case")

    def test_rejects_invalid_coverage_categories(self):
        for value in ("llm", ["llm", "llm"], [""], ["  "], [1]):
            suite = self.recorded()
            suite["coverage_categories"] = value
            with self.subTest(value=value):
                self.assertInvalid(suite, "coverage_categories must be unique nonempty")

    def test_observation_messages_require_string_role_and_content(self):
        for messages in ([{"role": "user"}], [{"role": 1, "content": "hi"}], ["hi"]):
            with self.subTest(messages=messages), self.assertRaisesRegex(ValueError, "string role and content"):
                validate_observation({"messages": messages})
        validate_observation({"messages": [{"role": "user", "content": "hi"}]})

    def test_observation_rejects_non_list_evidence_and_non_string_output(self):
        for key in ("tools", "retrieval_context", "messages", "trace"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, f"Observation {key} must be a list"):
                validate_observation({key: {}})
        with self.assertRaisesRegex(ValueError, "output must be a string"):
            validate_observation({"output": 1})
        with self.assertRaisesRegex(ValueError, "JSON object"):
            validate_observation(["output"])

    def test_observation_rejects_nan_and_infinity(self):
        for value in (float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_observation({"output": "answer", "usage": {"tokens": value}})

    def test_trials_argument_overrides_suite_trials(self):
        suite = self.live()
        suite["trials"] = 5
        seen = []
        report = run_suite(suite, self.root, trials=3, target_invoker=lambda p: seen.append(p["trial"]) or {"output": "answer"})
        self.assertEqual(seen, [1, 2, 3])
        self.assertEqual(report["summary"]["total"], 3)
        self.assertEqual(suite["trials"], 5)

    def test_recorded_mode_runs_one_trial_without_target_duration(self):
        report = run_suite(self.recorded(), self.root)
        self.assertEqual([(t["trial"], t["target_duration_ms"]) for t in report["trials"]], [(1, None)])
        self.assertIsNone(report["target"])
        self.assertIsNone(report["target_source_sha256"])

    def test_target_exception_becomes_error_trial_with_no_graders(self):
        def broken(payload):
            raise RuntimeError("boom")
        report = run_suite(self.live(), self.root, target_invoker=broken)
        trial = report["trials"][0]
        self.assertEqual((trial["status"], trial["error"], trial["graders"]), ("error", "RuntimeError: boom", []))
        self.assertNotIn("observation", trial)
        self.assertEqual(report["cases"][0]["errors"], 1)

    def test_target_payload_excludes_grading_data_and_forwards_faults(self):
        suite = self.live()
        suite["cases"][0].update(context={"user": "u1"}, faults=[{"tool": "search", "error": "timeout"}])
        payloads = []
        run_suite(suite, self.root, target_invoker=lambda p: payloads.append(p) or {"output": "answer"})
        self.assertEqual(payloads, [{"case_id": "case", "trial": 1, "input": "question", "context": {"user": "u1"},
                                     "faults": [{"tool": "search", "error": "timeout"}]}])

    def test_grader_exception_is_grader_error_not_trial_crash(self):
        graders = [{"type": "contains", "path": "/usage/tokens", "expected": "1"}, {"type": "equals", "expected": "answer"}]
        report = run_suite(self.recorded({"output": "answer", "usage": {"tokens": 5}}, graders), self.root)
        trial = report["trials"][0]
        self.assertEqual(trial["status"], "error")
        self.assertNotIn("error", trial)
        broken, ok = trial["graders"]
        self.assertEqual((broken["status"], broken["score"], broken["reason"]),
                         ("error", None, "ValueError: contains requires string evidence"))
        self.assertEqual(ok["status"], "passed")

    def test_missing_evidence_verdict_has_no_score_and_names_pointer(self):
        report = run_suite(self.recorded(graders=[{"type": "equals", "path": "/state/done", "expected": True}]), self.root)
        verdict = report["trials"][0]["graders"][0]
        self.assertEqual((verdict["status"], verdict["score"]), ("missing_evidence", None))
        self.assertIn("/state/done", verdict["reason"])

    def test_advisory_graders_do_not_decide_trial_status(self):
        graders = [{"type": "equals", "expected": "answer"},
                   {"id": "style", "type": "contains", "expected": "missing", "advisory": True},
                   {"id": "trace", "type": "equals", "path": "/absent", "expected": 1, "advisory": True}]
        report = run_suite(self.recorded(graders=graders), self.root)
        trial = report["trials"][0]
        self.assertEqual(trial["status"], "passed")
        self.assertEqual([(g["status"], g.get("advisory")) for g in trial["graders"]],
                         [("passed", None), ("failed", True), ("missing_evidence", True)])

    def test_per_case_flags_and_pass_all_trials_for_flaky_case(self):
        suite = self.live()
        suite["cases"].append({"id": "stable", "input": "q", "graders": [{"type": "equals", "expected": "answer"}]})
        flaky = lambda p: {"output": "answer" if p["case_id"] == "stable" or p["trial"] == 1 else "wrong"}
        report = run_suite(suite, self.root, trials=3, target_invoker=flaky)
        cases = {c["id"]: c for c in report["cases"]}
        self.assertEqual((cases["case"]["passed"], cases["case"]["success_rate"]), (1, 1 / 3))
        self.assertEqual((cases["case"]["any_trial_passed"], cases["case"]["all_trials_passed"]), (True, False))
        self.assertEqual((cases["stable"]["any_trial_passed"], cases["stable"]["all_trials_passed"]), (True, True))
        self.assertEqual(report["summary"]["success_rate"], 4 / 6)
        self.assertEqual(report["summary"]["pass_all_trials"], 0.5)

    def test_never_passing_case_has_no_pass_flags(self):
        report = run_suite(self.recorded({"output": "wrong"}), self.root)
        case = report["cases"][0]
        self.assertEqual((case["any_trial_passed"], case["all_trials_passed"]), (False, False))
        self.assertEqual(report["summary"]["pass_all_trials"], 0)

    def test_dataset_digest_ignores_observations_but_suite_digest_does_not(self):
        before = run_suite(self.recorded(), self.root)
        after = run_suite(self.recorded({"output": "other"}), self.root)
        self.assertEqual(before["dataset_sha256"], after["dataset_sha256"])
        self.assertEqual(before["case_contracts"], after["case_contracts"])
        self.assertNotEqual(before["suite_sha256"], after["suite_sha256"])

    def test_dataset_digest_ignores_trials_and_target_settings(self):
        invoker = lambda p: {"output": "answer"}
        one = run_suite(self.live(), self.root, target_invoker=invoker)
        suite = self.live()
        suite["target"]["timeout_seconds"] = 5
        two = run_suite(suite, self.root, trials=2, target_invoker=invoker)
        self.assertEqual(one["dataset_sha256"], two["dataset_sha256"])
        self.assertNotEqual(one["suite_sha256"], two["suite_sha256"])
        changed = self.live()
        changed["cases"][0]["input"] = "different question"
        self.assertNotEqual(one["dataset_sha256"], run_suite(changed, self.root, target_invoker=invoker)["dataset_sha256"])

    def test_compare_rejects_unsupported_schema(self):
        report = run_suite(self.recorded(), self.root)
        with self.assertRaisesRegex(ValueError, "Unsupported report schema"):
            compare_reports(dict(report, schema_version=2), report)

    def test_compare_rejects_recorded_against_live_with_same_dataset(self):
        recorded = run_suite(self.recorded(), self.root)
        live = run_suite(self.live(), self.root, target_invoker=lambda p: {"output": "answer"})
        self.assertEqual(recorded["dataset_sha256"], live["dataset_sha256"])
        with self.assertRaisesRegex(ValueError, "Recorded and live"):
            compare_reports(recorded, live)

    def test_compare_reports_improvement_and_metric_improvement(self):
        comparison = compare_reports(run_suite(self.recorded({"output": "wrong"}), self.root),
                                     run_suite(self.recorded(), self.root))
        self.assertEqual(comparison["regressions"], [])
        self.assertEqual(comparison["improvements"], [{"id": "case", "baseline": 0.0, "candidate": 1.0, "delta": 1.0}])
        self.assertEqual(comparison["metric_improvements"][0]["score_delta"], 1.0)
        self.assertEqual(comparison["metric_regressions"], [])

    def test_compare_flags_metric_regression_without_status_change(self):
        graders = [{"type": "retrieval_recall", "expected": ["a", "b"], "threshold": 0.5}]
        before = run_suite(self.recorded({"retrieval_context": [{"id": "a"}, {"id": "b"}]}, graders), self.root)
        after = run_suite(self.recorded({"retrieval_context": [{"id": "a"}]}, graders), self.root)
        comparison = compare_reports(before, after)
        self.assertEqual(comparison["regressions"], [])
        metric, = comparison["metric_regressions"]
        self.assertEqual((metric["baseline_score"], metric["candidate_score"], metric["score_delta"], metric["pass_rate_delta"]),
                         (1.0, 0.5, -0.5, 0.0))

    def test_compare_flags_lost_score_as_metric_regression(self):
        graders = [{"type": "equals", "path": "/state", "expected": "done"}]
        before = run_suite(self.recorded({"output": "a", "state": "done"}, graders), self.root)
        after = run_suite(self.recorded({"output": "a"}, graders), self.root)
        comparison = compare_reports(before, after)
        metric, = comparison["metric_regressions"]
        self.assertEqual((metric["candidate_score"], metric["score_delta"]), (None, None))
        self.assertEqual(comparison["candidate_errors"], 1)

    def test_compare_rejects_different_case_sets_with_forged_dataset(self):
        before = run_suite(self.recorded(), self.root)
        after = run_suite(self.recorded(), self.root)
        after["cases"][0] = dict(after["cases"][0], id="renamed")
        with self.assertRaisesRegex(ValueError, "different cases"):
            compare_reports(before, after)

    def test_source_digest_for_python_command_and_inline_argv(self):
        (self.root / "judge.py").write_text("print(1)\n")
        app_sha = hashlib.sha256((self.root / "app.py").read_bytes()).hexdigest()
        judge_sha = hashlib.sha256((self.root / "judge.py").read_bytes()).hexdigest()
        self.assertEqual(source_digest({"type": "python", "path": "app.py"}, self.root), app_sha)
        self.assertEqual(source_digest({"type": "command", "argv": ["{python}", "judge.py", "--flag"]}, self.root),
                         digest({"judge.py": judge_sha}))
        self.assertIsNone(source_digest({"type": "command", "argv": ["{python}", "-c", "print(1)"]}, self.root))
        self.assertIsNone(source_digest({"type": "command", "argv": ["{python}", "-c", "x" * 5000]}, self.root))
        self.assertIsNone(source_digest(None, self.root))
