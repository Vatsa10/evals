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

if __name__ == "__main__":
    unittest.main()
