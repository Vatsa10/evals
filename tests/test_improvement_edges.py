"""Edge cases for the guarded improvement loop in evals.improvement."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evals import improvement
from evals.cli import main
from evals.improvement import check, finish, load_session, start


class ImprovementEdgeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        self.app = self.root / "app.py"
        self.write_app("wrong")
        self.suite = {"schema_version": 1, "name": "response-quality", "mode": "live",
                      "target": {"type": "python", "path": "app.py"},
                      "cases": [{"id": "answer", "input": "question",
                                 "graders": [{"id": "correct", "type": "equals", "expected": "answer"}]}]}
        self.suite_path = self.write_suite(self.suite)
        self.session = self.root / "session"

    def write_app(self, value):
        self.app.write_text(f'def evaluate(request):\n    return {{"output": {value!r}}}\n', encoding="utf-8")

    def write_suite(self, suite, name="suite.json"):
        path = self.root / name
        path.write_text(json.dumps(suite), encoding="utf-8")
        return path

    def begin(self, **kwargs):
        kwargs.setdefault("track", [self.app])
        return start(self.suite_path, goal="Return the correct answer", output=self.session,
                     store=self.root / "history.db", **kwargs)[0]

    def cli(self, *argv):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([str(arg) for arg in argv])

    def test_start_rejects_missing_track_file_before_creating_a_session(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            self.begin(track=[self.root / "missing.py"])
        self.assertFalse(self.session.exists())

    def test_start_rejects_recorded_regression_suite(self):
        recorded = {"schema_version": 1, "name": "replay", "mode": "recorded",
                    "cases": [{"id": "answer", "input": "question", "observation": {"output": "answer"},
                               "graders": [{"type": "equals", "expected": "answer"}]}]}
        path = self.write_suite(recorded, "recorded.json")
        with self.assertRaisesRegex(ValueError, "live suites"):
            self.begin(regression_suites=[path])
        self.assertFalse(self.session.exists())

    def test_start_rejects_invalid_max_attempts(self):
        for value in (0, -1, True, 1.5, "3"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "max_attempts"):
                self.begin(max_attempts=value)
        self.assertFalse(self.session.exists())

    def test_start_rejects_invalid_trials_before_calling_the_target(self):
        for value in (0, -2, True):
            with self.subTest(value=value), patch("evals.improvement.run_suite") as run, \
                    self.assertRaisesRegex(ValueError, "trials must be a positive integer"):
                self.begin(trials=value)
            run.assert_not_called()
        self.assertFalse(self.session.exists())

    def test_start_requires_goal_and_tracked_files(self):
        with self.assertRaisesRegex(ValueError, "goal"):
            start(self.suite_path, goal="   ", track=[self.app], output=self.session)
        with self.assertRaisesRegex(ValueError, "Track at least one"):
            self.begin(track=[])
        self.assertFalse(self.session.exists())

    def test_start_refuses_to_track_a_frozen_grading_file(self):
        with self.assertRaisesRegex(ValueError, "separate"):
            self.begin(track=[self.app, self.suite_path])
        rubric = self.root / "rubric.txt"
        rubric.write_text("Be correct")
        with self.assertRaisesRegex(ValueError, "separate"):
            self.begin(track=[self.app, rubric], lock=[rubric])
        self.assertFalse(self.session.exists())

    def test_start_refuses_an_existing_output_directory(self):
        self.session.mkdir()
        with self.assertRaises(FileExistsError):
            self.begin()
        self.assertEqual(list(self.session.iterdir()), [])

    def test_reformatted_suite_still_counts_as_a_contract_change(self):
        session = self.begin()
        self.suite_path.write_text(json.dumps(self.suite, indent=2), encoding="utf-8")
        self.write_app("answer")
        with self.assertRaisesRegex(ValueError, "contract changed"):
            check(session, hypothesis="Fix the answer")
        self.assertEqual(load_session(session)[1]["attempts"], [])

    def test_edited_regression_suite_invalidates_check_and_finish(self):
        regression = deepcopy(self.suite)
        regression["name"] = "regression"
        path = self.write_suite(regression, "regression.json")
        session = self.begin(regression_suites=[path])
        regression["cases"][0]["graders"][0]["expected"] = "anything"
        self.write_suite(regression, "regression.json")
        with self.assertRaisesRegex(ValueError, "contract changed.*regression.json"):
            check(session, hypothesis="Weaken regression")
        with self.assertRaisesRegex(ValueError, "contract changed"):
            finish(session)
        self.assertFalse((session / "decision.json").exists())

    def test_command_grader_script_is_locked(self):
        judge = self.root / "judge.py"
        judge.write_text('import json, sys\njson.load(sys.stdin)\nprint(json.dumps({"score": 0, "reason": "strict"}))\n')
        self.suite["cases"][0]["graders"] = [{"id": "judge", "type": "custom",
                                              "adapter": {"type": "command", "argv": ["{python}", "judge.py"]}}]
        self.write_suite(self.suite)
        session = self.begin()
        self.assertIn(str(judge), load_session(session)[1]["locked_files"])
        judge.write_text('print(\'{"score": 1, "reason": "lenient"}\')\n')
        with self.assertRaisesRegex(ValueError, "contract changed.*judge.py"):
            check(session, hypothesis="Loosen the judge")

    def test_check_without_source_change_spends_an_attempt_and_is_not_ready(self):
        session = self.begin(max_attempts=2)
        attempt = check(session, hypothesis="Rerun unchanged")
        self.assertFalse(attempt["ready"])
        self.assertFalse(attempt["improved"])
        self.assertEqual(attempt["changed_files"], [])
        self.assertEqual(attempt["reason"], "No measurable improvement")
        self.assertEqual(self.cli("improve", "check", session, "--hypothesis", "Rerun again"), 1)
        self.assertEqual(self.cli("improve", "check", session, "--hypothesis", "Over budget"), 2)
        self.assertEqual(len(load_session(session)[1]["attempts"]), 2)

    def test_blank_hypothesis_does_not_spend_an_attempt(self):
        session = self.begin(max_attempts=1)
        for hypothesis in ("", "   ", None):
            with self.subTest(hypothesis=hypothesis), self.assertRaisesRegex(ValueError, "Describe the change"):
                check(session, hypothesis=hypothesis)
        self.assertEqual(load_session(session)[1]["attempts"], [])

    def test_candidate_errors_block_readiness(self):
        session = self.begin()
        self.app.write_text('def evaluate(request):\n    raise RuntimeError("boom")\n', encoding="utf-8")
        attempt = check(session, hypothesis="Broken change")
        self.assertFalse(attempt["ready"])
        self.assertEqual(attempt["reason"], "Evaluation errors remain")
        self.assertEqual(finish(session)["status"], "not_verified")

    def partial_suite(self):
        self.suite["cases"].append({"id": "other", "input": "second",
                                    "graders": [{"id": "correct", "type": "equals", "expected": "other"}]})
        self.write_suite(self.suite)

    def test_partial_improvement_is_not_ready_by_default(self):
        self.partial_suite()
        session = self.begin()
        self.write_app("answer")
        attempt = check(session, hypothesis="Fix the first case")
        self.assertTrue(attempt["improved"])
        self.assertFalse(attempt["ready"])
        self.assertEqual(attempt["reason"], "Primary acceptance checks still fail")
        self.assertEqual(finish(session)["status"], "not_verified")

    def test_allow_partial_verifies_a_measured_partial_improvement(self):
        self.partial_suite()
        session = self.begin(allow_partial=True)
        self.write_app("answer")
        attempt = check(session, hypothesis="Fix the first case")
        self.assertTrue(attempt["ready"])
        self.assertEqual(finish(session)["status"], "verified_improvement")

    def test_regression_suite_failing_at_baseline_does_not_block_a_fix(self):
        regression = deepcopy(self.suite)
        regression["name"] = "known-failure"
        regression["cases"][0]["graders"][0]["expected"] = "never"
        path = self.write_suite(regression, "regression.json")
        session = self.begin(regression_suites=[path])
        self.write_app("answer")
        attempt = check(session, hypothesis="Fix primary")
        self.assertTrue(attempt["ready"], attempt["reason"])
        self.assertEqual(len(attempt["comparisons"]), 2)

    def test_finish_exit_codes_follow_the_decision(self):
        cases = {"verified_improvement": ("wrong", "answer", 0),
                 "baseline_satisfied": ("answer", None, 0),
                 "not_verified": ("wrong", None, 1)}
        for status, (before, after, code) in cases.items():
            with self.subTest(status=status):
                self.session = self.root / status
                self.write_app(before)
                session = self.begin()
                if after:
                    self.write_app(after)
                    self.assertEqual(self.cli("improve", "check", session, "--hypothesis", "Fix it"), 0)
                self.assertEqual(self.cli("improve", "finish", session), code)
                decision = json.loads((session / "decision.json").read_text())
                self.assertEqual(decision["status"], status)

    def test_not_verified_leaves_session_open_and_closed_session_rejects_checks(self):
        session = self.begin()
        decision = finish(session)
        self.assertEqual(decision["status"], "not_verified")
        self.assertIsNone(decision["selected_attempt"])
        self.assertEqual(load_session(session)[1]["status"], "active")
        self.write_app("answer")
        self.assertTrue(check(session, hypothesis="Fix after review")["ready"])
        closed = finish(session)
        self.assertEqual(closed["status"], "verified_improvement")
        with self.assertRaisesRegex(ValueError, "already closed"):
            check(session, hypothesis="Another try")
        self.assertEqual(finish(session), closed)

    def test_baseline_satisfied_requires_unchanged_application(self):
        self.write_app("answer")
        session = self.begin()
        self.write_app("answer ")
        decision = finish(session)
        self.assertEqual(decision["status"], "not_verified")
        self.assertEqual(load_session(session)[1]["status"], "active")

    def test_load_session_rejects_missing_and_unsupported_directories(self):
        with self.assertRaises(FileNotFoundError):
            load_session(self.root / "nowhere")
        bad = self.root / "bad"
        bad.mkdir()
        (bad / "session.json").write_text(json.dumps({"schema_version": 2}))
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            load_session(bad)
        self.assertEqual(self.cli("improve", "status", self.root / "nowhere"), 2)
        self.assertEqual(self.cli("improve", "finish", bad), 2)
        self.assertFalse((bad / ".lock").exists())

    def test_application_edited_during_evaluation_records_an_error_attempt(self):
        session = self.begin()
        self.write_app("answer")
        real = improvement.evaluate_specs

        def edit_midway(state, directory, label):
            reports = real(state, directory, label)
            self.write_app("something else")
            return reports

        with patch("evals.improvement.evaluate_specs", side_effect=edit_midway), \
                self.assertRaisesRegex(ValueError, "changed during evaluation"):
            check(session, hypothesis="Racing edit")
        attempt = load_session(session)[1]["attempts"][0]
        self.assertEqual(attempt["status"], "error")
        self.assertFalse(attempt["ready"])
        self.assertFalse((session / ".lock").exists())

    def test_engine_change_invalidates_the_session(self):
        session = self.begin()
        with patch("evals.improvement.engine_hash", return_value="different"), \
                self.assertRaisesRegex(ValueError, "engine changed"):
            check(session, hypothesis="Fix with a new engine")
        self.assertEqual(load_session(session)[1]["attempts"], [])
