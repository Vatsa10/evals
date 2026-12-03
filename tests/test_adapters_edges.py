from pathlib import Path
import sys
import tempfile
import unittest

from evals.adapters import invoke, reject_constant, validate_adapter


class AdapterEdgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def command(self, source, **extra):
        (self.root / "cmd.py").write_text(source, encoding="utf-8")
        return {"type": "command", "argv": ["{python}", "cmd.py"], **extra}

    def test_timeout_seconds_must_be_positive_finite_number(self):
        for timeout in (0, -1, float("inf"), float("nan"), True, "5", None):
            with self.subTest(timeout=timeout):
                with self.assertRaisesRegex(ValueError, "timeout_seconds must be a positive finite number"):
                    validate_adapter({"type": "command", "argv": ["x"], "timeout_seconds": timeout}, self.root)

    def test_adapter_must_be_object_of_known_type(self):
        with self.assertRaisesRegex(ValueError, "Adapter must be an object"):
            validate_adapter(["command"], self.root)
        for kind in (None, "shell", "Python"):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(ValueError, "Unknown adapter type"):
                    validate_adapter({"type": kind}, self.root)

    def test_command_argv_must_be_nonempty_list_of_nonempty_strings(self):
        for argv in (None, "python app.py", [], [""], ["python", 1], ["python", None]):
            with self.subTest(argv=argv):
                with self.assertRaisesRegex(ValueError, "argv must be a nonempty list of strings"):
                    validate_adapter({"type": "command", "argv": argv}, self.root)

    def test_python_adapter_requires_existing_file_and_identifier_function(self):
        with self.assertRaisesRegex(ValueError, "file does not exist"):
            validate_adapter({"type": "python", "path": "missing.py"}, self.root)
        with self.assertRaisesRegex(ValueError, "file does not exist"):
            validate_adapter({"type": "python", "path": "."}, self.root)
        (self.root / "app.py").write_text("def evaluate(r):\n    return r\n")
        for function in ("not-a-name", "", 3):
            with self.subTest(function=function):
                with self.assertRaisesRegex(ValueError, "function must be a function name"):
                    validate_adapter({"type": "python", "path": "app.py", "function": function}, self.root)
        validate_adapter({"type": "python", "path": "app.py"}, self.root)

    def test_python_placeholder_runs_current_interpreter(self):
        config = self.command('import json,sys\nprint(json.dumps({"exe": sys.executable, "in": json.load(sys.stdin)}))\n')
        result = invoke(config, {"input": "hi"}, self.root)
        self.assertEqual(result, {"exe": sys.executable, "in": {"input": "hi"}})

    def test_command_runs_in_suite_root(self):
        config = self.command('import json,os\nprint(json.dumps(os.getcwd()))\n')
        self.assertEqual(Path(invoke(config, {}, self.root)).resolve(), self.root.resolve())

    def test_timeout_raises_runtime_error_with_limit(self):
        config = self.command("import time\ntime.sleep(5)\n", timeout_seconds=0.3)
        with self.assertRaisesRegex(RuntimeError, r"Adapter timed out after 0\.3 seconds"):
            invoke(config, {}, self.root)

    def test_nonzero_exit_reports_code_and_stripped_stderr_tail(self):
        config = self.command('import sys\nsys.stderr.write("x" * 5000 + "END\\n")\nsys.exit(3)\n')
        with self.assertRaises(RuntimeError) as caught:
            invoke(config, {}, self.root)
        message = str(caught.exception)
        self.assertTrue(message.startswith("Adapter exited 3: "))
        self.assertTrue(message.endswith("END"))
        self.assertEqual(len(message), len("Adapter exited 3: ") + 3999)

    def test_non_json_or_multiple_values_on_stdout_are_rejected(self):
        for source in ('print("hello")', 'print("{}")\nprint("{}")', ""):
            with self.subTest(source=source):
                with self.assertRaisesRegex(RuntimeError, "exactly one JSON value"):
                    invoke(self.command(source), {}, self.root)

    def test_non_finite_numbers_on_stdout_are_rejected(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token):
                with self.assertRaisesRegex(RuntimeError, "exactly one JSON value"):
                    invoke(self.command(f'print(\'{{"score": {token}}}\')'), {}, self.root)

    def test_non_finite_payload_is_rejected_before_running(self):
        config = self.command('open("ran", "w").close()\nprint("{}")\n')
        with self.assertRaises(ValueError):
            invoke(config, {"score": float("nan")}, self.root)
        self.assertFalse((self.root / "ran").exists())

    def test_reject_constant_names_the_token(self):
        with self.assertRaisesRegex(ValueError, "Invalid JSON number: NaN"):
            reject_constant("NaN")


if __name__ == "__main__":
    unittest.main()
