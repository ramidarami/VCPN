"""The installed demo runs only the reviewed, bundled shipping project."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import vcpn
from vcpn import cli, walkthrough


class WheelDemo(unittest.TestCase):
    def test_packaged_fixture_matches_readable_example_byte_for_byte(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "regression_demo"
        names = ("plan.json", "shop.py", "tests/__init__.py", "tests/test_shop.py")
        self.assertEqual(walkthrough._fixture(), {n: (example / n).read_bytes() for n in names})

    def test_altered_resource_stops_before_starting_a_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "demo_data"
            data.mkdir()
            for resource in walkthrough._FILES.values():
                (data / resource).write_bytes(b"changed")
            with patch.object(walkthrough.resources, "files", return_value=Path(tmp)):
                with self.assertRaisesRegex(SystemExit, "Bundled demo files changed"):
                    walkthrough._fixture()

    def test_demo_has_no_project_or_execution_options(self):
        parser = cli.build_parser()
        for arg in ("project", "--project=project", "--allow-exec", "--allow-local-exec"):
            with self.subTest(arg=arg), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    parser.parse_args(["demo", arg])
                self.assertEqual(error.exception.code, 2)

    def test_demo_ignores_files_in_the_callers_directory(self):
        # Use the same package as this test in both source and installed runs.
        package_root = Path(vcpn.__file__).resolve().parents[1]
        launch = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "runpy.run_module('vcpn', run_name='__main__', alter_sys=True)")
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            for name in ("shop.py", "tests/test_shop.py", "examples/regression_demo/shop.py"):
                path = cwd / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("raise RuntimeError('unexpected local import')\n", encoding="utf-8")
            (cwd / "plan.json").write_bytes(b"invalid local plan")
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-c", launch, str(package_root), "demo"],
                cwd=cwd, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Revision preserved", result.stdout)
            self.assertIn("HANDOFF_RECHECK passed before editing", result.stdout)
            self.assertIn("Both checks passed (2/2)", result.stdout)
            self.assertFalse((cwd / ".vcpn").exists())
