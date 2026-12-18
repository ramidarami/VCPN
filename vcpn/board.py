"""Loopback-only progress board for one trusted local capsule."""
import hashlib
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import threading
import webbrowser

from ._board_page import PAGE, SCRIPT, STYLE
from .progress import check_capsule, read_capsule


def add_parser(subparsers):
    parser = subparsers.add_parser("board", help="watch recorded progress in a local browser")
    parser.add_argument("--no-open", action="store_true", help="print the private URL without opening it")


def _label(value):
    # Free-form project text stays local. Hide path-bearing labels as a whole,
    # including paths with spaces. Never include source, logs, or model responses.
    if re.search(r"[a-zA-Z]:[\\/]|\\\\|(?<!\w)/[^\s/]|~/", value):
        return "…"
    return " ".join(re.sub(r"[\u202a-\u202e\u2066-\u2069]", "", value).split())


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError
    return value


def snapshot(root, pinned):
    data, summary = read_capsule(root, pinned)
    if summary["pending"]:
        return {"state": "recovery"}
    if not summary["source_matches"]:
        return {"state": "stale"}

    states = data["nodes"]
    steps = []
    for node in data["plan"]["nodes"]:
        key = node["id"]
        item = states[key]
        dependencies = node.get("depends", [])
        if (not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", key)
                or not isinstance(dependencies, list)
                or not isinstance(node["tests"], list) or not node["tests"]):
            raise ValueError
        status = item["status"]
        if status == "PENDING":
            status = "READY" if all(states[d]["status"] == "DONE" for d in dependencies) else "WAITING"
        if any(dep not in states for dep in dependencies):
            raise ValueError
        steps.append(dict(id=key, goal=_label(node["goal"]), status=status,
                          requires=dependencies, checks=len(set(node["tests"])),
                          attempts=_count(item["attempts"])))
    # A recorded active step takes precedence over an earlier independent branch.
    focus = next((s["id"] for group in (("VERIFYING", "ACTIVE"), ("READY", "BLOCKED"))
                  for s in steps if s["status"] in group), None)
    if focus is None and summary["done"] != summary["total"]:
        raise ValueError
    if not re.fullmatch("[0-9a-f]{64}", data["revision"]):
        raise ValueError
    usage = {key: _count(data[key]) for key in
             ("calls", "input_tokens", "output_tokens", "unknown_usage_calls")}
    return dict(state="current", name=_label(data["name"]),
                goal=_label(data["identity"]["objective"] or ""),
                revision=data["revision"], plan=data["plan_hash"], steps=steps,
                done=summary["done"], total=summary["total"], blocked=summary["blocked"],
                focus=focus, usage=usage)


def _hash(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


_POLICY = (
    "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
    f"connect-src 'self'; style-src {_hash(STYLE)}; script-src {_hash(SCRIPT)}"
)


class _Handler(BaseHTTPRequestHandler):
    timeout = 4

    def log_message(self, *args):
        # The request path contains the private capability.
        pass

    def _send(self, status, body=b"", kind="text/plain"):
        self.send_response_only(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", _POLICY)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, *args, **kwargs):
        self._send(code)

    def do_GET(self):
        board = self.server
        if (self.headers.get_all("Host") != [board.authority]
                or self.headers.get_all("Origin", []) not in ([], ["http://" + board.authority])
                or self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")):
            return self._send(403)
        path = self.path.encode("latin1")
        if secrets.compare_digest(path, board.route):
            return self._send(200, PAGE, "text/html")
        if not secrets.compare_digest(path, board.route + b"status"):
            return self._send(404)
        try:
            # Serialize full revision scans even if several tabs are watching.
            with board.scanning:
                result = snapshot(board.root, board.pinned)
            body = json.dumps(result).encode()
        except Exception:
            # A busy database can be retried. Do not forward exception text or old data.
            return self._send(503)
        self._send(200, body, "application/json")


class Board(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        self.pinned = check_capsule(self.root).stat()
        self.route = ("/" + secrets.token_urlsafe(32) + "/").encode()
        self.scanning = threading.Lock()
        super().__init__(("127.0.0.1", 0), _Handler)
        self.authority = f"127.0.0.1:{self.server_port}"
        self.url = "http://" + self.authority + self.route.decode()


def execute(args, root: Path):
    try:
        with Board(root) as server:
            print("Private local board (Ctrl+C to stop)", flush=True)
            print(server.url, flush=True)
            if not args.no_open:
                try:
                    webbrowser.open(server.url)
                except (OSError, webbrowser.Error):
                    print("Open the URL above in a local browser.")
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, RuntimeError):
        print("Board unavailable. Check the project capsule and local port access.")
        return 2
    return 0
