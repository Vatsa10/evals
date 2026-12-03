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

if __name__ == "__main__":
    unittest.main()
