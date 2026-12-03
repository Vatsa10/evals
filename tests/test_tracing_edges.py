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

    def test_trace_records_timing_status_and_empty_span_list(self):
        with trace("t", input="q", thread_id="c", store=self.store) as request:
            request.update(output="a")
        saved = self.store.get("traces", request.receipt["trace_id"])
        self.assertEqual((saved["status"], saved["thread_id"], saved["observation"]["trace"]), ("ok", "c", []))
        self.assertGreaterEqual(saved["duration_ms"], 0)
        self.assertLessEqual(saved["started_at"], saved["finished_at"])
        self.assertEqual(self.store.counts()["alerts"], 0)

    def test_observe_inside_trace_adds_span_not_new_trace(self):
        @observe(name="renamed", kind="retriever")
        def fetch(query, limit=2):
            return ["doc"] * limit

        with trace("outer", input="q", store=self.store) as request:
            self.assertEqual(fetch("x"), ["doc", "doc"])
            request.update(output="a")
        self.assertEqual(self.store.counts()["traces"], 1)
        [record] = self.store.get("traces", request.receipt["trace_id"])["spans"]
        self.assertEqual((record["name"], record["kind"]), ("renamed", "retriever"))
        self.assertEqual(record["input"], {"query": "x"})
        self.assertEqual(record["output"], ["doc", "doc"])

    def test_outermost_observe_merges_dict_result_into_observation(self):
        @observe(store=self.store)
        def answer(question):
            return {"output": "yes", "state": {"done": True}}

        answer("q")
        [saved] = self.store.list("traces")
        self.assertEqual(saved["name"], "answer")
        self.assertEqual(saved["input"], {"question": "q"})
        self.assertEqual(saved["observation"]["state"], {"done": True})
        self.assertEqual(saved["observation"]["output"], "yes")

    def test_outermost_observe_ignores_non_text_non_dict_results(self):
        @observe(store=self.store)
        def count(question):
            return 3

        self.assertEqual(count("q"), 3)
        [saved] = self.store.list("traces")
        self.assertNotIn("output", saved["observation"])
        self.assertEqual(saved["spans"][0]["output"], 3)
        self.assertEqual(self.store.list("alerts")[0]["reason"].split(";")[0], "Incomplete capture: missing output")


if __name__ == "__main__":
    unittest.main()
