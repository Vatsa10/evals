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

    def test_bad_lines_name_the_line_and_write_nothing(self):
        good = {"input": "q", "ideal": "a"}
        cases = [([good, ["not", "an", "object"]], "Line 2: supports input"),
                 ([good, {"ideal": "a"}], "Line 2: supports input"),
                 ([good, {"input": "q", "ideal": "a", "metadata": {}}], "Line 2: supports input"),
                 ([good, {"input": "q"}], "Line 2: ideal must be a single string"),
                 ([good, {"input": "q", "ideal": ["a", "b"]}], "Line 2: ideal must be a single string"),
                 ([{"id": "x", **good}, {"id": "x", "input": "r", "ideal": "b"}], "Line 2: invalid or duplicate"),
                 ([good, good], "Line 2: invalid or duplicate"),
                 ([{"id": "  ", **good}], "Line 1: invalid or duplicate"),
                 ([{"id": 7, **good}], "Line 1: invalid or duplicate"),
                 (["", "  "], "Dataset has no samples")]
        output = self.root / "s.json"
        for lines, message in cases:
            with self.subTest(message=message, lines=lines):
                self.write(*lines)
                with self.assertRaisesRegex(ValueError, message):
                    import_jsonl(self.data, name="n", adapter="app.py", output=output)
                self.assertFalse(output.exists())
        self.write('{"input": "q", "ideal": NaN}')
        with self.assertRaises(ValueError):
            import_jsonl(self.data, name="n", adapter="app.py", output=output)
        self.write("{broken")
        with self.assertRaises(ValueError):
            import_jsonl(self.data, name="n", adapter="app.py", output=output)
        self.assertFalse(output.exists())

    def test_cli_passes_split_and_version_and_refuses_bad_names_and_overwrite(self):
        from contextlib import redirect_stderr, redirect_stdout
        import io
        from evals.cli import main
        self.write({"input": "q", "ideal": "a"})
        output = self.root / "s.json"

        def cli(*extra):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = main(["import-openai", str(self.data), "--name", "qa", "--adapter", "app.py",
                             "--output", str(output), *extra])
            return code, out.getvalue()

        for extra in (["--split", "dev/test"], ["--dataset-version", "v 1"], ["--split", ""]):
            with self.subTest(extra=extra):
                self.assertEqual(cli(*extra)[0], 2)
                self.assertFalse(output.exists())
        with self.assertRaisesRegex(ValueError, "adapter"):
            import_jsonl(self.data, name="qa", adapter="", output=output)
        code, out = cli("--split", "holdout", "--dataset-version", "v2")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"suite": "qa.holdout.v2", "cases": 1, "output": str(output)})
        before = output.read_text()
        self.assertEqual(cli()[0], 2)
        self.assertEqual(output.read_text(), before)


if __name__ == "__main__":
    unittest.main()
