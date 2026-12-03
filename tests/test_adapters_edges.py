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

if __name__ == "__main__":
    unittest.main()
