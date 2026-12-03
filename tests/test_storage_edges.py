import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from evals.artifacts import read_json, write_json
from evals.storage import Store


class StoreEdgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.store = Store(self.root / "history.db")

    def test_duplicate_id_is_rejected_within_a_kind_only(self):
        self.store.add("runs", {"id": "same"})
        with self.assertRaisesRegex(ValueError, "Duplicate runs record: same"):
            self.store.add("runs", {"id": "same"})
        self.store.add("traces", {"id": "same"})
        self.assertEqual(self.store.counts()["runs"], 1)
        self.assertEqual(self.store.counts()["traces"], 1)

if __name__ == "__main__":
    unittest.main()
