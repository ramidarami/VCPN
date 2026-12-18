# Start a Python project with VCPN

[Console and editor setup](CONSOLE.md) · [한국어](USER_GUIDE_KO.md) · 0.1.0a11 · Python 3.10 or newer

Try the offline demo first. Then create a private record of your goal and checks, export one function for editing and review the proposed change. You can do all of this without a model, GPU or virtual machine.

For the Windows ZIP, follow [the launcher guide](CONSOLE.md). The instructions below use the wheel and terminal.

## 1. Install and try the demo

Open the folder containing the trusted wheel. Create an environment outside the project you plan to work on.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS or Linux**

```sh
python3 -m venv .venv
. .venv/bin/activate
```

Install the wheel offline. If you have a trusted source checkout instead, run `python -m pip install .` from its root. A source install can download build tools.

```sh
python -m pip install --no-index --no-deps vcpn-0.1.0a11-py3-none-any.whl
vcpn demo
```

Once installed, `vcpn demo` works from any directory in that environment. It runs the bundled Python tests under your account with fixed edits in a temporary copy. Look for three results.

1. The small-order fee check passes and VCPN saves the revision.
2. Free shipping for every order passes the new check but breaks the previous one. VCPN blocks the change and preserves the revision.
3. A second process reopens the capsule. `HANDOFF_RECHECK` passes before the next edit and both checks pass at the end.

The demo removes its copy on exit. It makes no model requests.

## Watch an existing project

Run this in the project root to try the console without creating a capsule.

```sh
vcpn setup --background
```

Check the detected runner. Approve local tests only if you trust this project and later edits to run with your user permissions. Use unittest or install pytest in the same environment. Run the checks once before editing, then enable automatic checks if you want warnings after saves. A full pass creates a restore point. Back up your work separately.

Use `vcpn console` to reopen the controls. See the [console guide](CONSOLE.md) for chat and agent connections, optional rollback and isolation. Use `vcpn stop` to stop the service. Use `vcpn disconnect` to clear managed links for the current project or `vcpn uninstall` to clean up registered projects and remove the package. Plain pip removal skips cleanup.

The steps below describe the separate capsule workflow. Watching files does not complete plan steps. Editing a project directly can invalidate its capsule revision.

## 2. Choose what to change

Use a clean working copy with no secrets. Keep separate acceptance tests outside it. To practice with the source distribution, run these commands from its root. Choose a fresh destination.

```sh
python -c "import shutil; shutil.copytree('examples/mini_shop', '../shop-demo')"
cd ../shop-demo
vcpn start "Fix discount and shipping"
```

For your own project, open its directory and replace the quoted goal. From another directory use `vcpn --project PATH start "Your goal"`. Put `--project` before the command. Relative draft paths are relative to your terminal's working directory.

The verifier imports modules from the project root. It does not install external dependencies or configure a separate `src/` import path.

**Read the preview before saving.** It writes nothing and runs no project code or tests. In Mini Shop, look for `shop/cart.py:discount` and `shop/checkout.py:shipping` in order. Two of three recognized methods link to those functions. The integration check remains for final discovery.

- `start` looks for unique, undecorated top-level functions in UTF-8 Python files and plain `unittest.TestCase` methods under `tests/test*.py`. It links direct calls through imports. A link alone cannot prove coverage or correctness.
- Exact function names in your goal propose the work order. If there is only one directly linked function, check that it matches your intent. To choose explicitly, repeat `--target` in order. Each step depends on the previous one and shares the project goal.
- With one explicit target, `--check` adds a recognized test method. Repeat it for additional checks. Review indirect links yourself. For different goals per step, custom dependencies or invariants, use a reviewed plan below. `start` ignores an existing `plan.json`.

```sh
vcpn start "Fix discount and shipping" --target shop/cart.py:discount --target shop/checkout.py:shipping
vcpn start "Update shipping" --target shop/checkout.py:shipping --check tests.test_shop.ShopTests.test_integration
```

Choose **one** preview. Repeat that exact command with the printed `--accept --revision HASH` suffix, replacing `HASH` with the full source hash. A changed snapshot requires a new preview. Using `--accept` alone approves the current selection without comparing it to an earlier preview.

VCPN creates `.vcpn/` with all steps pending. It refuses to overwrite an existing capsule. Keep this folder private and back it up with the matching source. It can contain source code, decisions and diagnostic data.

## 3. See progress and review an edit

From the project directory, run `vcpn board` in a separate terminal with the same environment active. The live board reads recorded progress locally. Use `vcpn board --no-open` to print the private URL without opening a browser. Keep the URL private and press Ctrl+C in that terminal to stop the server.

```sh
vcpn next
vcpn next --draft ../edit.py
```

Use `vcpn next --json` for structured output. Choose a new draft filename outside the project. The draft contains one function and a first-line comment with the task hash. Keep the comment and function signature intact. Edit only the function body, yourself or with a trusted local editor. Leave the original project untouched.

```sh
vcpn review ../edit.py
```

Inspect the diff and candidate SHA-256. This checks syntax and edit scope without executing the draft or marking the task complete. After any further edit, review again. The candidate hash is separate from the source hash used at registration.

**Optional experimental application** requires a verified [disposable Hyper-V session](ISOLATION.md). Stop at review if you do not have one. Never run generated code directly on the host. Replace `SHA256` with the reviewed candidate hash and `SESSION` and `MEDIA` with the verified directories. Run from a non-elevated terminal.

```sh
vcpn review ../edit.py --apply SHA256 --hyperv-session SESSION --hyperv-media MEDIA
```

Inspect `vcpn hud` and `vcpn events` afterward. The offline demo provides no live validation of this experimental path. A recorded `DONE` applies to the registered checks at the recorded revision. Run independent acceptance checks on a separate grading copy in isolation.

## 4. Resume or connect an agent

- Reopen the same copy and run `vcpn next`. Keep the whole capsule. Exported JSON alone cannot restore a session.
- Record project decisions with `vcpn remember pricing "Discounts apply before shipping"`. Add `--node ID` to scope a decision. Read them with `vcpn memory`. These notes can enter model context. `vcpn clear-cache` removes only reconstructible context.
- Configure a trusted stdio host to launch `vcpn --project PATH mcp` for [read-only progress](MCP.md). By default it shares counts and source or recovery status. Adding `--share-task` also exposes goals, target and check names and notes. It omits function bodies, but text you put into a note may itself be sensitive. MCP cannot intercept external edits.

## Advanced workflows

**Use an existing plan.** On a fresh copy, follow the [sample plan](../examples/regression_demo/plan.json). Each step needs a unique ID, goal, existing file and function, and explicit unittest selectors. Use `depends` for earlier steps and keep dependencies acyclic. Include regression and integration checks. From the project directory run `vcpn init --plan plan.json` once. Review [snapshot limits and privacy](SECURITY.md).

**Use a local model.** Follow [isolated verification](ISOLATION.md). A normal `run` handles one ready function, with a default budget of three attempts per step and model identity. Review the result before continuing. A change of model identity triggers a recheck of earlier work. Reopening the terminal with the same identity does not force a full rerun.

**Inspect scripted handoff in a persistent copy.** From the source distribution root, make a second fresh Mini Shop copy. Inspect the bundled files before granting consent. The following fixture commands execute Python locally and are only for this trusted example.

```sh
python -c "import shutil; shutil.copytree('examples/mini_shop', '../fixture-demo')"
vcpn --project ../fixture-demo init --plan ../fixture-demo/plan.json
vcpn --project ../fixture-demo run --provider fixture --model fixture-A --allow-exec
vcpn --project ../fixture-demo run --provider fixture --model fixture-B --allow-exec
vcpn --project ../fixture-demo events
```

Look for `HANDOFF_RECHECK` before the new `REQUEST`. This legacy fixture runner lacks per-check receipts. To run the trusted source suite from the release root after installation, use `python -I -B -m unittest discover -s tests -v`.

## When a step stops

| Signal | Next action |
|---|---|
| No direct test link | Confirm the target and add a recognized `--check` for that one function, or prepare a reviewed plan. |
| `BLOCKED` | Inspect `hud` and private `events`. Check the failed contract, dependencies and remaining budget. |
| `STALE` or changed plan | Preserve both versions. Restore matching source and capsule backups or start on a fresh copy after reviewing changes. |
| Interrupted promotion | Keep a backup and use `recover` with the original [verification boundary](ISOLATION.md). |
| Missing checks or failed handoff | Stop and restore a matching backup. Never edit receipts or mark a step complete manually. |

[Security and limits](SECURITY.md) · [Historical measurements and limitations](../benchmarks/README.md)
