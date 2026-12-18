"""Exercise the documented demo against the same package as this test process."""
from pathlib import Path
import os
import subprocess
import sys
import unittest

import vcpn


class Quickstart(unittest.TestCase):
    def test_regression_and_handoff_across_processes(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "quickstart.py"
        env = dict(os.environ, PYTHONPATH=str(Path(vcpn.__file__).resolve().parents[1]),
                   PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run([sys.executable, "-B", str(example)], env=env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Revision preserved", result.stdout)
        self.assertIn("HANDOFF_RECHECK passed before editing", result.stdout)
        self.assertIn("Both checks passed (2/2)", result.stdout)
