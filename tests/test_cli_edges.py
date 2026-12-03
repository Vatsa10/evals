from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from evals.cli import breakdown, explain_failures, main, reliability, wilson


class CliEdgeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_wilson_bounds_at_extremes_and_large_n(self):
        low, high = wilson(0, 10)
        self.assertEqual(low, 0.0)
        self.assertTrue(0.2 < high < 0.35)
        low, high = wilson(10, 10)
        self.assertEqual(high, 1.0)
        self.assertTrue(0.65 < low < 0.8)
        low, high = wilson(5000, 10000)
        self.assertLess(high - low, 0.03)
        self.assertTrue(low < 0.5 < high)


if __name__ == "__main__":
    unittest.main()
