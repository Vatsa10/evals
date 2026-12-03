from pathlib import Path
import unittest

from evals.importers import otel_attribute

FIXTURES = Path(__file__).parent / "fixtures" / "traces"


class ImporterTests(unittest.TestCase):
    def test_otel_aliases_read_old_new_and_flattened_names(self):
        self.assertEqual(otel_attribute({"gen_ai.input.messages": "new"}, "input"), "new")
        self.assertEqual(otel_attribute({"gen_ai.prompt": "old"}, "input"), "old")
        flat = {"gen_ai.completion.0.role": "assistant", "gen_ai.completion.0.content": "hi"}
        self.assertEqual(otel_attribute(flat, "output"), [{"role": "assistant", "content": "hi"}])
        self.assertEqual(otel_attribute({"session.id": "c1"}, "conversation"), "c1")
        self.assertIsNone(otel_attribute({"gen_ai.prompt_tokens": 3}, "input"))
