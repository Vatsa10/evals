"""Edge cases for executing project briefs in evals.workflows."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evals.artifacts import read_json, write_json
from evals.briefs import create
from evals.cli import main
from evals.engine import run_suite
from evals.workflows import start, status


class WorkflowEdgeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        self.app = self.root / "app.py"
        self.write_app("wrong")
        self.suite = {"schema_version": 1, "name": "actual-app", "mode": "live",
                      "target": {"type": "python", "path": "app.py"},
                      "cases": [{"id": "answer", "input": "question",
                                 "graders": [{"type": "equals", "expected": "answer"}]}]}
        write_json(self.root / "suite.json", self.suite)
        self.path = self.root / "evaluations" / "brief.json"
        self.output = self.root / "workflow"
        self.answers = {"mode": "evaluate", "target": "Application response", "goal": "Answer correctly",
                        "success_criteria": ["Return answer"],
                        "assets": {"entrypoint": "app.py:evaluate", "suite": "suite.json"},
                        "execution": {"environment": "local", "side_effects": "none"}}

    def write_app(self, value):
        self.app.write_text(f'def evaluate(request):\n    return {{"output": {value!r}}}\n', encoding="utf-8")

    def brief(self, **answers):
        return create(self.path, answers=self.answers | answers, project_root=self.root)

    def improve(self, **constraints):
        return self.brief(mode="improve", constraints={"allowed_changes": ["app.py"]} | constraints)

    def cli(self, *argv):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([str(arg) for arg in argv])

    def test_cli_rejects_not_ready_brief_and_unknown_workflow(self):
        create(self.path, answers={"mode": "evaluate"}, project_root=self.root)
        with patch("evals.workflows.run_suite") as invoke:
            self.assertEqual(self.cli("workflow", "start", self.path, "--output", self.output), 2)
        invoke.assert_not_called()
        self.assertFalse(self.output.exists())
        self.assertEqual(self.cli("workflow", "status", self.output), 2)
        with self.assertRaises(FileNotFoundError):
            status(self.output)

    def test_cli_exits_zero_when_evaluation_passes(self):
        self.write_app("answer")
        self.brief()
        self.assertEqual(self.cli("workflow", "start", self.path, "--output", self.output), 0)
        manifest = status(self.output)
        self.assertEqual(manifest["status"], "evaluation_complete")
        self.assertNotIn("improvement_status", manifest)

    def test_default_output_is_inside_the_project(self):
        project = self.root / "project"
        project.mkdir()
        os.rename(self.app, project / "app.py")
        write_json(project / "suite.json", self.suite)
        create(self.path, answers=self.answers, project_root=project)
        directory, manifest = start(self.path)
        self.assertEqual(directory.parent, project / ".evals" / "workflows")
        self.assertEqual(manifest["project_root"], str(project))

    def test_status_reports_open_improvement_without_a_decision(self):
        self.improve(max_attempts=1)
        start(self.path, output=self.output)
        manifest = status(self.output)
        self.assertEqual(manifest["status"], "baseline_ready")
        self.assertEqual(manifest["improvement_status"], "active")
        self.assertEqual(manifest["attempts_used"], 0)
        self.assertNotIn("decision", manifest)

    def test_plan_counts_regression_suites_trials_and_attempts(self):
        write_json(self.root / "regression.json", self.suite | {"name": "regression"})
        self.brief(mode="improve", assets={"suite": "suite.json", "regression_suites": ["regression.json"]},
                   constraints={"allowed_changes": ["app.py"], "trials": 2, "max_attempts": 1,
                                "max_target_calls": 7})
        with patch("evals.workflows.start_improvement") as invoke, \
                self.assertRaisesRegex(ValueError, "up to 8 target adapter calls; brief budget is 7"):
            start(self.path, output=self.output)
        invoke.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_evaluate_mode_ignores_regression_suites(self):
        self.brief(assets={"suite": "suite.json", "regression_suites": ["missing.json"]},
                   constraints={"max_target_calls": 1})
        _, manifest = start(self.path, output=self.output)
        self.assertEqual(manifest["planned_target_calls"], 1)
        self.assertEqual(manifest["summary"]["failed"], 1)

    def test_recorded_suites_are_limited(self):
        recorded = {"schema_version": 1, "name": "replay", "mode": "recorded",
                    "cases": [{"id": "answer", "input": "question", "observation": {"output": "answer"},
                               "graders": [{"type": "equals", "expected": "answer"}]}]}
        write_json(self.root / "recorded.json", recorded)
        self.brief(assets={"suite": "recorded.json"}, constraints={"trials": 3})
        with self.assertRaisesRegex(ValueError, "cannot be repeated"):
            start(self.path, output=self.output)
        self.path.unlink()
        self.brief(mode="improve", assets={"suite": "recorded.json"}, constraints={"allowed_changes": ["app.py"]})
        with self.assertRaisesRegex(ValueError, "require live suites"):
            start(self.path, output=self.output)
        self.assertFalse(self.output.exists())

    def test_missing_locked_reference_stops_before_execution(self):
        self.brief(assets={"suite": "suite.json", "locked_files": ["rubric.md"]})
        with patch("evals.workflows.run_suite") as invoke, self.assertRaisesRegex(ValueError, "rubric.md"):
            start(self.path, output=self.output)
        invoke.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_improvement_start_failure_is_saved_in_the_manifest(self):
        self.improve(allowed_changes=["app.py", "suite.json"])
        with self.assertRaisesRegex(ValueError, "separate"):
            start(self.path, output=self.output)
        manifest = status(self.output)
        self.assertEqual(manifest["status"], "error")
        self.assertIn("separate", manifest["error"])
        self.assertNotIn("session", manifest)

    def test_invalid_reports_and_traces_stop_before_output(self):
        write_json(self.root / "trace.json", {"name": "", "observation": {"output": "x"}})
        self.brief(mode="trace", assets={"traces": ["trace.json"]})
        with self.assertRaisesRegex(ValueError, "nonempty name"):
            start(self.path, output=self.output)
        self.path.unlink()
        self.brief(mode="report", assets={"reports": ["missing.json"]})
        with self.assertRaises(FileNotFoundError):
            start(self.path, output=self.output)
        self.assertFalse(self.output.exists())

    def test_report_mode_compares_baseline_and_candidate(self):
        write_json(self.root / "baseline.json", run_suite(self.suite, self.root))
        self.write_app("answer")
        write_json(self.root / "candidate.json", run_suite(self.suite, self.root))
        self.brief(mode="report", assets={"reports": ["baseline.json", "candidate.json"]})
        _, manifest = start(self.path, output=self.output)
        self.assertEqual(manifest["status"], "report_ready")
        self.assertTrue(Path(manifest["report_site"]["index"]).is_file())
        self.assertEqual(read_json(self.output / "workflow.json")["status"], "report_ready")
