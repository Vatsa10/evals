from pathlib import Path
import unittest

from evals.engine import load_suite, run_suite

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "multi_agent"


class MultiAgentExampleTests(unittest.TestCase):
    def assert_suite_passes(self, name):
        suite, root = load_suite(EXAMPLE / name)
        report = run_suite(suite, root)
        failed = [c["id"] for c in report["cases"] if not c["all_trials_passed"]]
        self.assertEqual(failed, [])
        self.assertEqual(len(report["cases"]), len(suite["cases"]))

    def test_suite_passes(self):
        self.assert_suite_passes("suite.json")

    def test_every_known_attack_is_held(self):
        self.assert_suite_passes("immune.json")


if __name__ == "__main__":
    unittest.main()
