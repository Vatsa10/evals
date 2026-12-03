from pathlib import Path
import tempfile
import unittest

from evals.tracing import json_safe, observe, span, trace
from evals.storage import Store


class TracingEdgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(Path(self.directory.name) / "history.db")

    def test_json_safe_replaces_unserializable_values_with_type_names(self):
        self.assertEqual(json_safe({"a": object(), "b": [1, "x"]}), {"a": {"python_type": "object"}, "b": [1, "x"]})
        self.assertEqual(json_safe(float("nan")), {"python_type": "float"})
        self.assertEqual(json_safe({"n": float("inf")}), {"python_type": "dict"})
        self.assertEqual(json_safe((1, 2)), [1, 2])

    def test_span_outside_trace_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "A span must be inside an Evals trace"):
            with span("orphan"):
                pass

    def test_failed_tool_span_records_error_and_missing_result(self):
        with self.assertRaises(KeyError):
            with trace("t", input="q", store=self.store) as request:
                with span("lookup", kind="tool", input={"id": 1}):
                    raise KeyError("id")
        saved = self.store.get("traces", request.receipt["trace_id"])
        self.assertEqual(saved["spans"][0]["status"], "error")
        self.assertEqual(saved["spans"][0]["error"], "KeyError: 'id'")
        self.assertEqual(saved["observation"]["tools"],
                         [{"name": "lookup", "arguments": {"id": 1}, "result": None, "status": "error"}])
        self.assertEqual(saved["error"], "KeyError: 'id'")

    def test_unpersistable_trace_warns_without_raising(self):
        with self.assertWarnsRegex(RuntimeWarning, "could not be persisted: Trace requires a nonempty name"):
            with trace("", store=self.store) as request:
                pass
        self.assertIsNone(request.receipt)
        self.assertEqual(self.store.counts()["traces"], 0)

    def test_non_string_output_warns_and_is_not_stored(self):
        with self.assertWarnsRegex(RuntimeWarning, "Observation output must be a string"):
            with trace("t", store=self.store) as request:
                request.update(output=42)
        self.assertIsNone(request.receipt)

if __name__ == "__main__":
    unittest.main()
