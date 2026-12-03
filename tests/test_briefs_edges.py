"""Edge cases for durable project briefs in evals.briefs."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from evals.artifacts import read_json, write_json
from evals.briefs import TEMPLATE, create, load, merge, readiness, update, validate
from evals.cli import main


class BriefEdgeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        self.path = self.root / "evaluations" / "brief.json"

    def cli(self, *argv):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([str(arg) for arg in argv])

    def test_partial_nested_answers_keep_template_defaults(self):
        brief = create(self.path, answers={"assets": {"suite": "suite.json"}, "constraints": {"trials": 2}},
                       project_root=self.root)
        self.assertEqual(brief["assets"], TEMPLATE["assets"] | {"suite": "suite.json"})
        self.assertEqual(brief["constraints"], TEMPLATE["constraints"] | {"trials": 2})
        self.assertIsNone(TEMPLATE["assets"]["suite"])
        self.assertEqual(TEMPLATE["constraints"]["trials"], 1)

    def test_update_merges_sections_and_replaces_lists(self):
        create(self.path, answers={"success_criteria": ["first"],
                                   "assets": {"entrypoint": "app.py:evaluate", "locked_files": ["a.txt"]}},
               project_root=self.root)
        result = update(self.path, {"success_criteria": ["second"], "assets": {"locked_files": ["b.txt"]}})
        self.assertEqual(result["success_criteria"], ["second"])
        self.assertEqual(result["assets"]["entrypoint"], "app.py:evaluate")
        self.assertEqual(result["assets"]["locked_files"], ["b.txt"])
        self.assertEqual(read_json(self.path), result)

    def test_unknown_nested_fields_are_rejected_before_writing(self):
        for answers in ({"assets": {"dataset": "x"}}, {"constraints": "fast"}, {"execution": {"region": "eu"}}):
            with self.subTest(answers=answers), self.assertRaisesRegex(ValueError, "Unknown brief"):
                create(self.path, answers=answers, project_root=self.root)
        self.assertFalse(self.path.exists())

    def test_readiness_lists_missing_fields_per_mode(self):
        base = merge(TEMPLATE, {"target": "App", "goal": "Be right"})
        expected = {
            None: ["mode"],
            "evaluate": ["success_criteria", "assets.entrypoint", "execution.environment", "execution.side_effects"],
            "improve": ["success_criteria", "assets.entrypoint", "constraints.allowed_changes",
                        "execution.environment", "execution.side_effects"],
            "trace": ["assets.entrypoint", "execution.environment", "execution.side_effects"],
            "report": ["assets.reports"],
        }
        for mode, missing in expected.items():
            with self.subTest(mode=mode):
                status = readiness(merge(base, {"mode": mode}))
                self.assertFalse(status["ready"])
                self.assertEqual(status["missing"], missing)
        draft = readiness(deepcopy(TEMPLATE))
        self.assertEqual(draft["missing"], ["mode", "target", "goal"])
        self.assertEqual(draft["questions"][0]["options"], ["evaluate", "improve", "trace", "report"])

    def test_captured_traces_and_suites_satisfy_their_requirements(self):
        base = merge(TEMPLATE, {"target": "App", "goal": "Inspect"})
        trace = readiness(merge(base, {"mode": "trace", "assets": {"traces": ["trace.json"]}}))
        self.assertTrue(trace["ready"], trace["missing"])
        evaluate = readiness(merge(base, {"mode": "evaluate", "success_criteria": ["Correct"],
                                          "assets": {"suite": "suite.json"},
                                          "execution": {"environment": "local", "side_effects": "none"}}))
        self.assertTrue(evaluate["ready"], evaluate["missing"])
        self.assertEqual(evaluate["questions"], [])

    def test_project_root_is_relative_to_the_brief_file(self):
        project = self.root / "project"
        project.mkdir()
        brief = create(self.path, project_root=project)
        self.assertEqual(brief["project_root"], os.path.join("..", "project"))
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        os.chdir(elsewhere)
        self.assertEqual(load(self.path)[1], project)

    def test_project_root_defaults_to_the_working_directory(self):
        self.assertEqual(create(self.path)["project_root"], "..")
        self.assertEqual(load(self.path)[1], self.root)
        other = self.root / "other.json"
        self.assertEqual(create(other, answers={"goal": "Known"})["project_root"], ".")

    def test_answered_project_root_is_kept_unless_an_argument_overrides_it(self):
        (self.root / "app").mkdir()
        kept = create(self.root / "kept.json", answers={"project_root": "app"})
        self.assertEqual(kept["project_root"], "app")
        replaced = create(self.root / "replaced.json", answers={"project_root": "app"}, project_root=self.root)
        self.assertEqual(replaced["project_root"], ".")

    def test_load_rejects_missing_project_root(self):
        create(self.path, answers={"project_root": "missing"})
        with self.assertRaisesRegex(ValueError, "project_root is not an existing directory"):
            load(self.path)
        with self.assertRaisesRegex(ValueError, "project_root is not an existing directory"):
            update(self.path, {"goal": "Anything"})
        self.assertIsNone(read_json(self.path)["goal"])

    def test_create_refuses_to_overwrite_existing_brief(self):
        create(self.path, answers={"goal": "Original"}, project_root=self.root)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "already exists"):
            create(self.path, answers={"goal": "Replacement"}, project_root=self.root)
        self.assertEqual(self.cli("brief", "init", self.path, "--project-root", self.root), 2)
        self.assertEqual(self.path.read_bytes(), before)

    def test_validate_rejects_malformed_briefs(self):
        good = deepcopy(TEMPLATE)
        validate(good)
        bad = {"schema_version True": good | {"schema_version": True},
               "null project_root": good | {"project_root": None},
               "blank target": good | {"target": "  "},
               "extra key": good | {"owner": "me"},
               "three reports": good | {"assets": good["assets"] | {"reports": ["a", "b", "c"]}},
               "blank list item": good | {"system_types": [""]},
               "unknown environment": good | {"execution": {"environment": "cloud", "side_effects": None}},
               "zero budget": good | {"constraints": good["constraints"] | {"max_target_calls": 0}}}
        for label, brief in bad.items():
            with self.subTest(label), self.assertRaises(ValueError):
                validate(brief)
        write_json(self.path, bad["extra key"])
        with self.assertRaisesRegex(ValueError, "Invalid brief schema"):
            load(self.path)
