from pathlib import Path
import tempfile
import unittest

from evals.engine import run_suite
from evals.report_site import build_report_site, build_snapshot, public_summary, verify_snapshot
from evals.reporting import content_hash


class ReportSiteEdgeTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "app.py").write_text('def evaluate(request):\n    return {"output": "correct"}\n')

    def suite(self, output="correct"):
        return {"schema_version": 1, "name": "application", "mode": "recorded",
                "cases": [{"id": "answer", "input": "question", "observation": {"output": output},
                           "graders": [{"type": "equals", "expected": "correct"}]}]}

    def live_report(self):
        suite = self.suite()
        suite.update(mode="live", target={"type": "python", "path": "app.py"})
        del suite["cases"][0]["observation"]
        return run_suite(suite, self.root, target_invoker=lambda p: {"output": "correct"})

    def test_verify_rejects_malformed_snapshots(self):
        good = build_snapshot(run_suite(self.suite(), self.root))
        for snapshot in ([], dict(good, schema_version=2), {k: v for k, v in good.items() if k != "version"},
                         dict(good, version=1)):
            with self.subTest(snapshot=type(snapshot).__name__), self.assertRaisesRegex(ValueError, "Invalid report snapshot"):
                verify_snapshot(snapshot)

    def test_verify_fails_when_any_field_or_the_version_is_edited(self):
        good = build_snapshot(run_suite(self.suite(), self.root))
        for edited in (dict(good, privacy="Everything is public."), dict(good, comparison={"regressions": []}),
                       dict(good, version="0" * 64)):
            with self.subTest(edited=sorted(edited)), self.assertRaisesRegex(ValueError, "hash mismatch"):
                verify_snapshot(edited)

    def test_verify_requires_candidate_even_with_consistent_hash(self):
        payload = {"schema_version": 1, "runs": {}, "comparison": None, "privacy": "x"}
        with self.assertRaisesRegex(ValueError, "missing its candidate summary"):
            verify_snapshot(dict(payload, version=content_hash(payload)))

    def test_snapshot_without_baseline_has_no_comparison(self):
        snapshot = build_snapshot(run_suite(self.suite(), self.root))
        self.assertIsNone(snapshot["comparison"])
        self.assertEqual(list(snapshot["runs"]), ["candidate"])

    def test_full_dataset_comparison_is_verification_eligible_only_when_live(self):
        recorded = build_snapshot(run_suite(self.suite("wrong"), self.root), run_suite(self.suite(), self.root))
        self.assertEqual(recorded["comparison"]["scope"], "full_dataset")
        self.assertFalse(recorded["comparison"]["verification_eligible"])
        self.assertEqual(recorded["comparison"]["regressions"][0]["id"], "answer")
        live = build_snapshot(self.live_report(), self.live_report())
        self.assertTrue(live["comparison"]["verification_eligible"])
        self.assertEqual(live["comparison"]["shared_cases"], ["answer"])

    def test_public_summary_keeps_identity_and_drops_trial_payloads(self):
        suite = self.suite()
        suite["environment"] = {"provider": "acme", "model": "m1", "configuration": {"key": "secret"}}
        summary = public_summary(run_suite(suite, self.root))
        provenance = summary["provenance"]
        self.assertEqual(provenance["declared_environment"], {"provider": "acme", "model": "m1"})
        self.assertEqual(provenance["configuration_sha256"], content_hash({"key": "secret"}))
        self.assertNotIn("trials", summary)
        self.assertNotIn("observation", str(summary))

    def test_site_keeps_one_immutable_snapshot_per_version(self):
        output = self.root / "site"
        first = build_report_site(run_suite(self.suite(), self.root), output)
        second = build_report_site(run_suite(self.suite("wrong"), self.root), output)
        self.assertNotEqual(first["snapshot"], second["snapshot"])
        self.assertEqual(len(list(output.glob("report-*.json"))), 2)
        self.assertIn(Path(second["snapshot"]).name, Path(second["index"]).read_text(encoding="utf-8"))
