from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from evals.cli import main
from evals.importers import from_langfuse, from_langsmith, from_otel, import_traces, otel_attribute
from evals.storage import Store

FIXTURES = Path(__file__).parent / "fixtures" / "traces"


class ImporterTests(unittest.TestCase):
    def test_otel_aliases_read_old_new_and_flattened_names(self):
        self.assertEqual(otel_attribute({"gen_ai.input.messages": "new"}, "input"), "new")
        self.assertEqual(otel_attribute({"gen_ai.prompt": "old"}, "input"), "old")
        flat = {"gen_ai.completion.0.role": "assistant", "gen_ai.completion.0.content": "hi"}
        self.assertEqual(otel_attribute(flat, "output"), [{"role": "assistant", "content": "hi"}])
        self.assertEqual(otel_attribute({"session.id": "c1"}, "conversation"), "c1")
        self.assertIsNone(otel_attribute({"gen_ai.prompt_tokens": 3}, "input"))

    def test_otel_groups_spans_by_trace_and_reads_messages(self):
        traces = {t["source"]["trace_id"][:4]: t for t in from_otel(FIXTURES / "otel.json")}
        self.assertEqual(len(traces), 4)
        agent = traces["5b8e"]
        self.assertEqual((agent["name"], agent["thread_id"], agent["input"]),
                         ("invoke_agent support-bot", "conv-42", "Where is order 1234?"))
        self.assertEqual(agent["observation"]["output"], "Order 1234 shipped yesterday.")
        legacy = traces["0af7"]
        self.assertEqual((legacy["input"], legacy["thread_id"]), ("Cancel my subscription", "conv-7"))
        self.assertEqual(legacy["observation"]["messages"][0], {"role": "system", "content": "You are a billing assistant."})
        self.assertEqual((traces["9c1e"]["input"], traces["9c1e"]["observation"]), (None, {}))

    def test_otel_tool_spans_become_tool_calls(self):
        agent = next(t for t in from_otel(FIXTURES / "otel.json") if t["name"] == "invoke_agent support-bot")
        self.assertEqual(agent["observation"]["tools"], [{"name": "lookup_order", "arguments": {"order_id": "1234"}}])

    def test_otel_error_status_marks_the_trace_errored(self):
        traces = {t["source"]["trace_id"][:4]: t for t in from_otel(FIXTURES / "otel.json")}
        self.assertEqual((traces["4bf9"]["status"], traces["4bf9"]["error"]),
                         ("error", "RateLimitError: 429 rate limit exceeded"))
        self.assertNotIn("status", traces["5b8e"])

    def test_langfuse_traces_read_input_output_and_generations(self):
        chat, failed, empty = from_langfuse(FIXTURES / "langfuse.json")
        self.assertEqual((chat["input"], chat["thread_id"]), ("Where is order 1234?", "session-42"))
        self.assertEqual(chat["observation"]["output"], "Order 1234 shipped yesterday.")
        self.assertEqual([m["role"] for m in chat["observation"]["messages"]], ["user", "assistant", "tool", "assistant"])
        self.assertEqual(failed["input"], "Refund order 99")
        self.assertEqual((empty["input"], empty["observation"]), (None, {}))

    def test_langfuse_error_level_marks_the_trace_errored(self):
        chat, failed, _ = from_langfuse(FIXTURES / "langfuse.json")
        self.assertEqual((failed["status"], failed["error"]), ("error", "RateLimitError: 429 rate limit exceeded"))
        self.assertNotIn("status", chat)

    def test_langfuse_tool_spans_become_tool_calls(self):
        chat = from_langfuse(FIXTURES / "langfuse.json")[0]
        self.assertEqual(chat["observation"]["tools"], [{"name": "lookup_order", "arguments": {"order_id": "1234"}}])

    def test_langsmith_runs_group_into_traces(self):
        chat, failed, empty = from_langsmith(FIXTURES / "langsmith.jsonl")
        self.assertEqual((chat["name"], chat["input"], chat["thread_id"]),
                         ("support_agent", "Where is order 1234?", "thread-42"))
        self.assertEqual(chat["observation"]["output"], "Order 1234 shipped yesterday.")
        self.assertEqual([m["role"] for m in chat["observation"]["messages"]], ["user", "assistant", "tool", "assistant"])
        self.assertEqual((failed["input"], failed["thread_id"]), ("Refund order 99", "thread-43"))
        self.assertEqual((empty["input"], empty["observation"]), (None, {}))

    def test_langsmith_run_error_marks_the_trace_errored(self):
        chat, failed, _ = from_langsmith(FIXTURES / "langsmith.jsonl")
        self.assertEqual((failed["status"], failed["error"]), ("error", "RateLimitError('Error code: 429 - rate limit exceeded')"))
        self.assertNotIn("status", chat)

    def test_langsmith_tool_runs_become_tool_calls(self):
        chat = from_langsmith(FIXTURES / "langsmith.jsonl")[0]
        self.assertEqual(chat["observation"]["tools"], [{"name": "lookup_order", "arguments": {"order_id": "1234"}}])

    def test_import_records_traces_with_policy_and_capture_alerts(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store = Store(directory / "evals.db")
        policy = {"name": "no-refunds", "graders": [{"id": "polite", "type": "contains", "expected": "shipped"}]}
        summary = import_traces(FIXTURES / "otel.json", "otel", store, policy, directory)
        self.assertEqual((len(summary["traces"]), len(summary["errored"]), len(summary["incomplete"])), (4, 1, 1))
        self.assertEqual(len(summary["failed"]), 3)  # every trace without "shipped" in its reply breaks the rule
        reasons = [alert.get("reason", "") for alert in store.list("alerts")]
        self.assertTrue(any(reason.startswith("Incomplete capture") for reason in reasons))
        self.assertIn("RateLimitError: 429 rate limit exceeded", reasons)
        for fmt, other in (("langsmith", "otel.json"), ("langfuse", "langsmith.jsonl"), ("otel", "langfuse.json")):
            with self.assertRaisesRegex(ValueError, "Not a"):
                import_traces(FIXTURES / other, fmt, store)
        self.assertEqual(len(store.list("traces")), 4)

    def test_cli_prints_counts_failures_and_next_catch(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        policy = directory / "policy.json"
        policy.write_text(json.dumps({"graders": [{"type": "trace_rule", "expected": {"never": "lookup_order"}}]}))
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["import-traces", str(FIXTURES / "langsmith.jsonl"), "--format", "langsmith",
                         "--policy", str(policy), "--store", str(directory / "evals.db")])
        text = output.getvalue()
        failed = Store(directory / "evals.db").list("traces")
        chat = next(t for t in failed if t["source"]["trace_id"].startswith("a0"))
        self.assertEqual(code, 1)
        self.assertIn("Imported 3 traces", text)
        self.assertIn("1 errored; 1 incomplete captures", text)
        self.assertIn(f"  - {chat['id']}", text)
        self.assertIn(f"evals catch {chat['id']} --policy {policy}", text)

    def test_requested_tool_calls_stand_in_without_tool_spans(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "otel.json"
        output = json.dumps([{"role": "assistant", "parts": [{"type": "tool_call", "name": "refund", "arguments": {"id": 9}}]}])
        span = {"traceId": "t1", "spanId": "s1", "name": "chat", "attributes": [
            {"key": "gen_ai.output.messages", "value": {"stringValue": output}}]}
        path.write_text(json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}))
        self.assertEqual(from_otel(path)[0]["observation"]["tools"], [{"name": "refund", "arguments": {"id": 9}}])
