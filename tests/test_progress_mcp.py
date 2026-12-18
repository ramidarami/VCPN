"""Offline stdio tests. All capsule contents and receipts here are synthetic."""
import json
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from vcpn import core


SCRIPT = Path(__file__).resolve().parents[1] / "integrations" / "mcp" / "vcpn_progress.py"
INIT = dict(jsonrpc="2.0", id=1, method="initialize", params=dict(
    protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="test", version="1")))
READY = dict(jsonrpc="2.0", method="notifications/initialized")
CALL = dict(jsonrpc="2.0", id=2, method="tools/call", params=dict(name="vcpn_progress", arguments={}))
PRIVATE = "private_fixture_marker"


class ProgressMCP(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "shop #1 % 한글"
        self.root.mkdir()
        self.source = self.root / "shop.py"
        self.source.write_text(f"# {PRIVATE}\ndef price():\n    return 5\n", encoding="utf-8")
        plan = dict(objective=PRIVATE, nodes=[
            dict(id=key, goal=PRIVATE, file="shop.py", symbol="price",
                 tests=["tests.test_shop." + PRIVATE], depends=deps)
            for key, deps in (("one", []), ("two", ["one"]))])
        state = self.state = core.State.init(self.root, plan, PRIVATE)
        self.addCleanup(state.db.close)
        data = self.data = state.get()
        data["model"] = dict(id=PRIVATE)
        data["nodes"]["one"].update(status="DONE", evidence=dict(
            node="one", result="PASS", candidate_revision=data["revision"],
            test_log_sha256=core.digest(PRIVATE)))
        data["nodes"]["two"].update(status="BLOCKED", reason=PRIVATE)
        state.save(data, "NODE_DONE", dict(node="one", revision=data["revision"]))
        state.save(data, "BLOCKED", dict(reason=PRIVATE))

    def exchange(self, *messages):
        args = [sys.executable, "-I", "-B"]
        package_root = Path(core.__file__).resolve().parents[1]
        if package_root.name not in {"site-packages", "dist-packages"}:
            # Use the same explicitly selected source package as this test process.
            args += ["-c", "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); "
                     "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')",
                     str(package_root)]
        lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
        proc = subprocess.run([*args, str(SCRIPT), "--project", str(self.root)],
                              input=("\n".join(lines) + "\n").encode(), capture_output=True,
                              cwd=self.root, timeout=15, check=True)
        self.assertEqual(proc.stderr, b"")
        for marker in (PRIVATE, self.root.name, self.data["revision"], "shop.py", "tests.test_shop"):
            self.assertNotIn(marker, proc.stdout.decode())
        return [json.loads(line) for line in proc.stdout.splitlines()]

    def result(self):
        _, result = self.exchange(INIT, READY, CALL)
        self.assertEqual(result["id"], CALL["id"])
        return result["result"]

    def test_stdio_handshake_and_read_only_counts(self):
        def files():
            return {p: (p.stat().st_mtime_ns, core.digest(p.read_bytes()))
                    for p in self.root.rglob("*") if p.is_file()}

        before = files()
        listing = dict(jsonrpc="2.0", id="tools", method="tools/list")
        early, init, waiting, tools, answer = self.exchange(CALL, INIT, listing, READY, listing, CALL)
        self.assertEqual(early["error"]["code"], -32002)
        self.assertEqual(waiting["error"]["code"], -32002)
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(init["result"]["capabilities"], {"tools": {}})
        tool, = tools["result"]["tools"]
        self.assertEqual(tool["name"], "vcpn_progress")
        self.assertEqual(tool["inputSchema"], dict(type="object", properties={}, additionalProperties=False))
        result = answer["result"]
        self.assertFalse(result["isError"])
        self.assertEqual(json.loads(result["content"][0]["text"]),
                         dict(done=1, total=2, blocked=1, pending=False, source_matches=True))
        self.assertEqual(before, files())

    def test_only_empty_arguments_and_one_tool(self):
        bad = [dict(name="edit"), dict(name="vcpn_progress", project=PRIVATE)]
        bad.extend(dict(name="vcpn_progress", arguments=arg)
                   for arg in (None, [], {"project": PRIVATE}, {"command": PRIVATE}))
        replies = self.exchange(INIT, READY, *(dict(CALL, params=p) for p in bad),
                                dict(CALL, method="run"), "{", dict(CALL, method="ping"))
        self.assertEqual([r["error"]["code"] for r in replies[1:-1]],
                         [-32602] * len(bad) + [-32601, -32700])
        self.assertEqual(replies[-1]["result"], {})

    def test_pending_and_external_edits_hide_counts(self):
        for pending, matches in ((True, True), (True, False), (False, False)):
            with self.subTest(pending=pending, matches=matches):
                self.data["pending"] = dict(node="two", before=self.data["revision"],
                                            after=PRIVATE) if pending else None
                self.state.save(self.data, "FIXTURE", {})
                if not matches:
                    self.source.write_text("# changed\n", encoding="utf-8")
                result = self.result()
                self.assertTrue(result["isError"])
                self.assertEqual(json.loads(result["content"][0]["text"]),
                                 dict(done=None, total=None, blocked=None,
                                      pending=pending, source_matches=matches))

    def test_invalid_capsule_and_contract_fail_closed(self):
        for field, value in (("snapshot_schema", -1), ("nodes", {}),
                             ("nodes", {"one": {"status": "DONE"}, "two": {"status": "PENDING"}})):
            with self.subTest(field=field, value=value):
                self.state.save({**self.data, field: value}, "FIXTURE", {})
                self.assertTrue(self.result()["isError"])
        self.state.save(self.data, "FIXTURE", {})
        core.write_json(self.state.cap / "roadmap.graph.json", {"nodes": []})
        self.assertTrue(self.result()["isError"])

    def test_coverage_must_match_the_current_receipt(self):
        proof = self.data["nodes"]["one"]["evidence"]
        proof["checks_sha256"] = core.digest("checks")
        db = self.state.db
        core._write_coverage(db, proof, {core.digest(PRIVATE)})
        self.state.save(self.data, "FIXTURE", {})
        self.assertFalse(self.result()["isError"])
        for query in ("UPDATE committed_coverage SET ids='[]'",
                      "DELETE FROM committed_coverage"):
            with db:
                db.execute(query)
            self.assertTrue(self.result()["isError"])

    def test_replaced_database_is_not_followed(self):
        session = runpy.run_path(str(SCRIPT))["Session"](self.root)
        self.assertFalse(session.call()["isError"])
        self.state.db.close()
        path = self.state.cap / "state.sqlite"
        old = path.rename(path.with_suffix(".old"))
        self.assertTrue(self.result()["isError"])
        self.assertFalse(path.exists())
        path.write_bytes(old.read_bytes())
        self.assertTrue(session.call()["isError"])

    def test_wal_database_does_not_create_sidecars(self):
        self.state.db.close()
        path = self.state.cap / "state.sqlite"
        db = sqlite3.connect(path)
        try:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        finally:
            db.close()
        self.assertTrue(self.result()["isError"])
        self.assertEqual(list(self.state.cap.glob("state.sqlite-*")), [])
