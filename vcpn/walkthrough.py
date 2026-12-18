"""Two scripted sessions on a disposable copy of the trusted shipping example."""
from importlib import resources
import json
import multiprocessing
from pathlib import Path
import tempfile

from vcpn import core
from vcpn.local_verifier import LocalVerifier


# These are the only inputs the demo can run with local permissions.
_FILES = {
    "plan.json": "plan.json.txt",
    "shop.py": "shop.py.txt",
    "tests/__init__.py": "tests__init__.py.txt",
    "tests/test_shop.py": "test_shop.py.txt",
}
_FIXTURE_REVISION = "39220d0fe5048907449112d99a926c1fade1292721a4fdf94b6d0af7b6188c28"


def _fixture():
    data = resources.files("vcpn").joinpath("demo_data")
    source = {name: data.joinpath(resource).read_bytes() for name, resource in _FILES.items()}
    if core.revision(source) != _FIXTURE_REVISION:
        raise SystemExit("Bundled demo files changed. Reinstall VCPN from a trusted package.")
    return source


class Script:
    """Offline test double for the local adapter interface. No network or LLM."""

    provider = "ollama"
    strict_anchors = True
    benchmark_model = {"details": {"quantization_level": "scripted"}, "inference_sha256": "demo"}

    def __init__(self, identity, body):
        self.identity = self.resume_identity = identity
        self.body = body

    def complete(self, prompt, node, attempt):
        return json.dumps({"body": self.body}), None


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def step(state, session, body):
    verifier = LocalVerifier()
    accepted = core.run(state, Script(session, body), navigator=True,
                        max_attempts=1, verifier=verifier)
    return accepted, verifier.last_checks["methods"]


def start(root):
    state = core.State.init(root, core.read_json(root / "plan.json"), name="Shipping")
    try:
        accepted, checks = step(state, "example-A", "    return 0 if qualifies(total) else 5")
        small = "tests.test_shop.Shipping.test_small_order"
        large = "tests.test_shop.Shipping.test_large_order"
        require(accepted and checks[small] == "P", "Initial check failed")
        saved = state.get()["revision"]
        print("1  Capsule created. Small-order fee passed. Revision", saved[:12], flush=True)

        accepted, checks = step(state, "example-A", "    return True")
        require(not accepted and checks[small] == "F" and checks[large] == "P",
                "The proposed change must pass the new check and fail the old one")
        require(state.get()["revision"] == core.revision(state.snapshot()) == saved
                and state.get()["pending"] is None, "Rejected changes reached the project")
        require(state.get()["nodes"]["offer"]["status"] == "BLOCKED", "Expected a blocked offer")
        print("2  Blocked free shipping for everyone. New check passed, old check failed.",
              "Revision preserved.", flush=True)
    finally:
        state.db.close()


def resume(root):
    state = core.State(root)
    try:
        before = state.get()
        require(before["identity"]["objective"] and before["nodes"]["fee"]["status"] == "DONE",
                "Lost project goal or checkpoint")
        offset = len(state.events())
        accepted, checks = step(state, "example-B", "    return total >= 50")
        events = state.events()[offset:]
        recheck = next(e for e in events if e["kind"] == "HANDOFF_RECHECK")
        request = next(e for e in events if e["kind"] == "REQUEST")
        require(recheck["result"] == "PASS" and recheck["revision"] == before["revision"]
                and recheck["seq"] < request["seq"], "Unverified handoff")
        require(accepted and len(checks) == 2 and set(checks.values()) == {"P"}
                and all(v["status"] == "DONE" for v in state.get()["nodes"].values())
                and state.get()["revision"] == core.revision(state.snapshot()), "Incomplete result")
        print("3  New session. HANDOFF_RECHECK passed before editing. Both checks passed (2/2).",
              flush=True)
    finally:
        state.db.close()


def main():
    print("VCPN offline demo | scripted edits | real unittest checks", flush=True)
    fixture = _fixture()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, content in fixture.items():
            dest = root / name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(content)
        for target in (start, resume):
            child = multiprocessing.get_context("spawn").Process(target=target, args=(root,))
            child.start()
            child.join()
            if child.exitcode:
                raise SystemExit("Demo verification failed")


if __name__ == "__main__":
    main()
