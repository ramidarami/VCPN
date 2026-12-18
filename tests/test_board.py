"""Loopback tests with synthetic capsule records. No project code is run."""
import argparse
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from vcpn import board, core


class BoardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "local #1 한글"
        self.root.mkdir()
        self.source = self.root / "sample.py"
        self.source.write_text("# hidden_marker\n", encoding="utf-8")
        plan = dict(objective="배송 조건 유지", nodes=[
            dict(id="one", file="sample.py", symbol="fee", depends=[],
                 goal="<script>inert()</script>", tests=["tests.hidden_marker"]),
            dict(id="two", file="sample.py", symbol="offer", depends=["one"],
                 goal="Check " + str(self.root), tests=["tests.hidden_marker", "tests.more"])])
        self.state = core.State.init(self.root, plan, "Shop")
        self.addCleanup(self.state.db.close)
        self.data = self.state.get()
        self.data.update(model=dict(id="hidden_marker"), calls=1, unknown_usage_calls=1)
        self.state.save(self.data, "FIXTURE", dict(note="hidden_marker"))
        self.server = board.Board(self.root)
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(self.server.shutdown)
        self.path = self.server.route.decode()

    def request(self, path=None, method="GET", **headers):
        with closing(HTTPConnection(*self.server.server_address, timeout=4)) as conn:
            conn.request(method, self.path + "status" if path is None else path, headers=headers)
            response = conn.getresponse()
            content = response.read().decode()
            self.assertNotIn("hidden_marker", content)
            self.assertNotIn(self.root.name, content)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return response.status, content, response.headers

    def read(self):
        code, content, headers = self.request()
        self.assertEqual(code, 200)
        self.assertEqual(headers.get_content_type(), "application/json")
        return json.loads(content)

    def test_static_page_has_no_interpolated_project_data(self):
        code, page, headers = self.request(self.path)
        self.assertEqual(code, 200)
        self.assertNotIn("inert()", page)
        self.assertNotIn("innerHTML", page)
        self.assertIn("textContent", page)
        self.assertIn("한국어", page)
        self.assertIn("Copy handoff", page)
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        policy = headers["Content-Security-Policy"]
        for directive in ("default-src 'none'", "connect-src 'self'", "frame-ancestors 'none'"):
            self.assertIn(directive, policy)
        for tag in ("script", "style"):
            element = page.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
            self.assertIn(board._hash(element), policy)

    def test_private_loopback_and_no_mutating_routes(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        with board.Board(self.root) as other:
            self.assertNotEqual(other.route, self.server.route)
            self.assertEqual(self.request(other.route.decode())[0], 404)
        for path in ("/", "/status", self.path + "status?root=other", self.path + "sample.py"):
            self.assertEqual(self.request(path)[0], 404)
        for fields in ({"Host": "other.invalid"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.request(**fields)[0], 403)
        self.assertEqual(self.request(method="POST")[0], 501)

    def test_read_only_and_visible_fields(self):
        def files():
            return {p: (p.stat().st_mtime_ns, core.digest(p.read_bytes()))
                    for p in self.root.rglob("*") if p.is_file()}

        before = files()
        data = self.read()
        self.assertEqual(data["goal"], "배송 조건 유지")
        self.assertEqual(data["focus"], "one")
        self.assertEqual(data["steps"][0]["status"], "READY")
        self.assertEqual(data["steps"][1]["status"], "WAITING")
        self.assertEqual(data["steps"][1]["checks"], 2)
        self.assertEqual(data["steps"][1]["goal"], "…")
        self.assertEqual(data["usage"]["unknown_usage_calls"], 1)
        self.assertEqual(files(), before)

    def test_refresh_and_receipt_validation(self):
        self.assertEqual(self.read()["done"], 0)
        one, two = self.data["nodes"].values()
        one.update(status="DONE", evidence=dict(node="one", result="PASS",
                   test_log_sha256=core.digest("test"), candidate_revision=self.data["revision"]))
        two.update(status="BLOCKED", reason="hidden_marker", attempts=2)
        self.state.save(self.data, "FIXTURE", {})
        observed = self.read()
        self.assertEqual((observed["done"], observed["blocked"], observed["total"]), (1, 1, 2))
        self.assertEqual(observed["focus"], "two")
        self.assertEqual(observed["steps"][1]["attempts"], 2)
        one["evidence"]["result"] = "FAIL"
        self.state.save(self.data, "FIXTURE", {})
        self.assertEqual(self.request()[:2], (503, ""))

    def test_stale_and_recovery_hide_all_task_data(self):
        original = self.source.read_bytes()
        self.source.write_bytes(b"# changed")
        self.assertEqual(self.read(), {"state": "stale"})
        self.data["pending"] = dict(node="one", before=self.data["revision"], after="hidden_marker")
        self.state.save(self.data, "FIXTURE", {})
        self.assertEqual(self.read(), {"state": "recovery"})
        self.source.write_bytes(original)
        self.assertEqual(self.read(), {"state": "recovery"})
        self.data["pending"] = None
        self.state.save(self.data, "FIXTURE", {})
        self.assertEqual(self.read()["state"], "current")

    def test_replacement_requires_new_session(self):
        self.state.db.close()
        db = self.state.cap / "state.sqlite"
        old = db.rename(db.with_suffix(".old"))
        db.write_bytes(old.read_bytes())
        self.assertEqual(self.request()[:2], (503, ""))

    def test_no_open_and_interrupt(self):
        parser = argparse.ArgumentParser()
        board.add_parser(parser.add_subparsers())
        args = parser.parse_args(["board", "--no-open"])
        with (patch.object(board.webbrowser, "open") as launch,
              patch.object(board.Board, "serve_forever", side_effect=KeyboardInterrupt),
              patch("builtins.print") as output):
            self.assertEqual(board.execute(args, self.root), 0)
            launch.assert_not_called()
            self.assertTrue(output.call_args.args[0].startswith("http://127.0.0.1:"))
