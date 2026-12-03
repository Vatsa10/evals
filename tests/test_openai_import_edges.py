import json
from pathlib import Path
import tempfile
import unittest

from evals.openai_import import import_jsonl


class OpenAIImportEdgeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.data = self.root / "samples.jsonl"

    def write(self, *lines, encoding="utf-8"):
        self.data.write_text("\n".join(l if isinstance(l, str) else json.dumps(l) for l in lines) + "\n", encoding=encoding)

    def test_string_ideal_chat_input_ids_and_split_version_fields(self):
        chat = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]
        self.write({"id": "greet", "input": chat, "ideal": "hello"}, "", "   ", {"input": "2+2", "ideal": "4"},
                   encoding="utf-8-sig")
        suite = import_jsonl(self.data, name="math", adapter="app.py", output=self.root / "s.json",
                             split="test", version="2024-01")
        self.assertEqual(suite["name"], "math.test.2024-01")
        self.assertEqual(suite["dataset_source"]["split"], "test")
        self.assertEqual(suite["dataset_source"]["version"], "2024-01")
        self.assertEqual(suite["target"], {"type": "python", "path": "app.py"})
        first, second = suite["cases"]
        self.assertEqual((first["id"], first["input"]), ("greet", chat))
        self.assertEqual(first["graders"], [{"id": "exact_match", "type": "equals", "expected": "hello"}])
        self.assertRegex(second["id"], r"^sample-[0-9a-f]{16}$")
        self.assertEqual(json.loads((self.root / "s.json").read_text()), suite)


if __name__ == "__main__":
    unittest.main()
