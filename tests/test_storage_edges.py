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

    def test_invalid_kind_or_payload_is_rejected(self):
        for kind, payload in (("unknown", {}), ("runs", []), ("runs", "text"), ("runs", None)):
            with self.subTest(kind=kind, payload=payload):
                with self.assertRaisesRegex(ValueError, "Invalid record kind or payload"):
                    self.store.add(kind, payload)

    def test_id_must_be_nonempty_string(self):
        for record_id in ("", 7, None):
            with self.subTest(record_id=record_id):
                with self.assertRaisesRegex(ValueError, "nonempty string"):
                    self.store.add("runs", {"id": record_id})
        self.assertEqual(self.store.counts()["runs"], 0)

    def test_non_finite_payload_is_rejected_and_not_stored(self):
        with self.assertRaises(ValueError):
            self.store.add("runs", {"id": "nan", "score": float("nan")})
        self.assertIsNone(self.store.get("runs", "nan"))

    def test_add_fills_defaults_without_mutating_the_payload(self):
        payload = {"name": "request"}
        record = self.store.add("traces", payload)
        self.assertEqual(payload, {"name": "request"})
        self.assertEqual(len(record["id"]), 32)
        self.assertIn("created_at", record)
        self.assertEqual(self.store.get("traces", record["id"]), record)

    def test_get_returns_none_for_missing_or_other_kind(self):
        self.store.add("runs", {"id": "r1"})
        self.assertIsNone(self.store.get("runs", "missing"))
        self.assertIsNone(self.store.get("traces", "r1"))

    def test_list_limit_bounds(self):
        for limit in (0, 1001, -1, True, "5", 2.0):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ValueError, "invalid limit"):
                    self.store.list("runs", limit)
        self.assertEqual(self.store.list("runs", 1), [])
        self.assertEqual(self.store.list("runs", 1000), [])

    def test_list_rejects_unknown_kind(self):
        with self.assertRaisesRegex(ValueError, "Unknown record kind"):
            self.store.list("records")

    def test_list_limit_truncates_newest_first(self):
        for index in range(3):
            self.store.add("runs", {"id": f"r{index}", "created_at": f"2026-01-0{index + 1}"})
        self.assertEqual([r["id"] for r in self.store.list("runs", 2)], ["r2", "r1"])

    def test_thread_filter_orders_newest_first_and_breaks_ties_by_insertion(self):
        self.store.add("traces", {"id": "old", "thread_id": "t", "created_at": "2026-01-01"})
        self.store.add("traces", {"id": "other", "thread_id": "u", "created_at": "2026-01-05"})
        self.store.add("traces", {"id": "tie-a", "thread_id": "t", "created_at": "2026-01-03"})
        self.store.add("traces", {"id": "tie-b", "thread_id": "t", "created_at": "2026-01-03"})
        self.store.add("traces", {"id": "unthreaded", "created_at": "2026-01-04"})
        self.assertEqual([r["id"] for r in self.store.list("traces", thread_id="t")], ["tie-b", "tie-a", "old"])
        self.assertEqual(len(self.store.list("traces")), 5)

    def test_counts_on_empty_database_lists_every_kind(self):
        self.assertEqual(self.store.counts(), {"alerts": 0, "calibrations": 0, "runs": 0, "traces": 0})

    def test_store_path_comes_from_evals_store_environment_variable(self):
        target = self.root / "nested" / "env.db"
        with mock.patch.dict(os.environ, {"EVALS_STORE": str(target)}):
            store = Store()
        self.assertEqual(store.path, target.resolve())
        self.assertTrue(target.is_file())

    def test_explicit_path_overrides_environment_variable(self):
        with mock.patch.dict(os.environ, {"EVALS_STORE": str(self.root / "env.db")}):
            store = Store(self.root / "explicit.db")
        self.assertEqual(store.path.name, "explicit.db")
        self.assertFalse((self.root / "env.db").exists())


class ArtifactEdgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_write_json_failure_keeps_old_file_and_leaves_no_temp_file(self):
        path = self.root / "report.json"
        write_json(path, {"ok": True})
        with self.assertRaises(ValueError):
            write_json(path, {"score": float("nan")})
        self.assertEqual(read_json(path), {"ok": True})
        self.assertEqual([p.name for p in self.root.iterdir()], ["report.json"])

    def test_write_json_creates_parents_and_ends_with_newline(self):
        path = self.root / "a" / "b" / "out.json"
        write_json(path, [1, "two"])
        self.assertTrue(path.read_text(encoding="utf-8").endswith("]\n"))
        self.assertEqual(read_json(path), [1, "two"])

    def test_read_json_rejects_non_finite_numbers(self):
        path = self.root / "bad.json"
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token):
                path.write_text(f'{{"score": {token}}}', encoding="utf-8")
                with self.assertRaisesRegex(ValueError, f"Invalid JSON number: {token}"):
                    read_json(path)

    def test_read_json_accepts_byte_order_mark(self):
        path = self.root / "bom.json"
        path.write_bytes("﻿".encode("utf-8") + json.dumps({"a": 1}).encode("utf-8"))
        self.assertEqual(read_json(path), {"a": 1})


if __name__ == "__main__":
    unittest.main()
