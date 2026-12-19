# VCPN · Vibe-Coding Progress Navigator

## Universal Agent & Structural Guard · 0.1.0a13.dev12

**Keep project rules across sessions. Catch broken Python, JavaScript and TypeScript interfaces on the next edit.**

Install the wheel into a dedicated environment outside the project, then connect your coding host:

- **Codex (5 hooks + skill):** `vcpn plugin install --host codex`
- **Claude Code (4 hooks, safe `settings.json` merge):** `vcpn plugin install --host claude-code`
- **Universal MCP bundle (Cursor, Windsurf, Claude Desktop, any stdio host):** `vcpn plugin export ./vcpn-mcp --host mcp`
- **Local LLM proxy (Basalt / Ollama / OpenAI-compatible):** `vcpn setup --background` with deterministic auto-relevance gating (project prompts receive context; unrelated chat passes through byte-identically with zero manual toggles).

Registration is per folder and requires an explicit owner message (`VCPN register: <goal>`). Existing Python (`.py`) and JavaScript/TypeScript (`.js`, `.mjs`, `.cjs`, `.jsx`, `.ts`, `.mts`, `.cts`, `.tsx`) files can be protected structurally with no test suite.

When an edit breaks syntax, changes a signature or default parameter, removes a declaration, degrades a function to a stub, or violates import/call rules, the host receives the exact file, symbol, approved declaration (`approved_parameters`) and repair guidance. The plugin never runs project code or overwrites user files. For Python, a bounded pure-function behavior comparator also flags changed return values; JS/TS currently covers syntax and structural contract verification with an offline parser. JS/TS checks need Node.js 20+ on PATH. If the parser is unavailable, VCPN reports that the check could not complete. Runtime behavior and TypeScript type correctness require separate checks.

[Install, try and remove the plugin · 한국어 시작 안내](docs/CODEX_PLUGIN.md)

## Structural Guard

**No tests yet?** Approve a Python or JS/TS reference, edit in any tool and inspect structural changes on save. Restore one affected file after reviewing the warning. The console reports structural integrity separately from behavior. No AI or project code runs for this comparison.

[Try the no-test example · 한국어 사용법](docs/STRUCTURAL_GUARD.md)

Use the matching `0.1.0a13.dev12` wheel in a dedicated environment. The launcher, screenshots and older verification notes below describe the earlier published alpha 11 build.

## Published alpha 11

**Your AI fixed one thing. Did it break something else?**

VCPN watches your Python project between commits. When an edit breaks a passing test, you can restore the last passing files and check them again. A local project capsule keeps your goals, decisions and verification records available when you switch tools.

**0.1.0a11 · Python 3.10+ · Windows launcher · CLI · Local console · Read-only MCP · Apache-2.0**

[Quickstart](#quickstart) · [한국어 시작 안내](docs/CONSOLE_KO.md) · [Console](docs/CONSOLE.md) · [Verification](#verification) · [Historical results](#historical-results)

| Shipping example · 2/2 → 1/2 | Restore and recheck · 2/2 |
|---|---|
| ![One previously passing shipping test fails. The console offers to restore the last passing files.](docs/regression.png) | ![After restoring the files and running both tests again, both pass and no previous pass is lost.](docs/verified.png) |
| Free shipping accidentally applies to small orders. | The small-order fee is back. The large order still ships free. |

*Captured in the English console during a real offline run of the Shipping example. Local paths are hidden. No AI connection is needed.*

### Different Models. One Destination.

- **Protect.** Run trusted tests on save and see when a previously passing check fails.
- **Navigate.** Record the rules an edit must preserve. For a planned change, `vcpn next` shows the next task, its constraints and checks.
- **Continue.** Open the project in a new session and pick up from the recorded decisions and verified progress.

**Using a local model?** The optional proxy supports compatible Ollama, Basalt and OpenAI-style local endpoints. For supported chat requests it can insert a project note just before the latest user message, leaving the earlier prompt prefix intact. Actual cache reuse depends on the engine. [Connection guide](docs/CONSOLE.md)

### Where VCPN fits

| Manual Git commits | A single agent’s checkpoints | VCPN |
|---|---|---|
| You decide when to commit. | The agent defines when to capture a checkpoint. | A full check pass creates a restore point for watched files. |
| Run tests separately or add automation. | Test integration depends on the tool. | Optional checks on save identify previously passing tests that now fail. |
| Choose a revision and restore files. | Recovery follows the agent’s recorded scope. | Inspect the loss, restore covered files and recheck. |
| Share history and project notes. | Available context depends on the agent. | Carry project decisions and check records across sessions. |

Keep using Git for history and backups. VCPN is useful between commits, especially when several tools edit the same working copy.

## Quickstart

**Windows** · Download the latest Windows ZIP from **GitHub Releases**. Under **Assets**, choose `VCPN-0.1.0a11-Windows.zip`. The launcher needs Python 3.10+ with Tk and pip.

> Only allow local checks on projects and future edits you trust. They run with your account permissions.

1. Extract the entire ZIP to a new personal folder. Double-click **Start VCPN.cmd** and select **Try a new example**. The launcher installs the bundled wheel offline in its own environment.
2. Open the new Shipping example, record a goal and skip tool connections for now. Approve the example checks, turn on automatic checks and run them once. Confirm **2/2**.
3. In the **example copy only**, change `else 5` to `else 0` in `shop.py` and save. Look for **1/2** and one lost pass.
4. Select **Restore passing files**, confirm, then select **Recheck**. Both tests should pass again.

To try your own code, select **Choose my project folder**. For a project with its own dependencies, install the wheel in that environment. [Console setup and removal](docs/CONSOLE.md)

**No tests yet?** Start with one behavior you need to keep. Ask your coding assistant for a small test you can review.

> Write one or two Python `unittest` tests for a rule I want to keep. Ask me for the rule and an example if either is missing. Leave the application and existing tests unchanged. Show me the proposed test file and explain what would make each test fail. Wait for my review before running anything.

Check the examples and expected results yourself. Establish a passing baseline on trusted code before the next edit. VCPN can only detect regressions covered by your checks.

**Command line** · Download the wheel from the same release. In a clean Python environment, run the scripted offline walkthrough.

```sh
python -m pip install --no-index --no-deps vcpn-0.1.0a11-py3-none-any.whl
vcpn demo
```

**macOS and Linux · from source** · In a trusted checkout, open the directory containing `pyproject.toml` and use Python 3.10 or newer. This is a suggested installation path. Release testing was on Windows.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
vcpn demo
```

The [walkthrough](vcpn/walkthrough.py) uses real tests and scripted edits in a temporary example. It blocks a broken change before applying it, then rechecks the work in a new process. Neither example needs a model, GPU or API key.

## Work in your editor

From the root of your project, open the [setup window](docs/CONSOLE.md).

```sh
vcpn setup --background
```

- **Choose your checks.** Use `unittest` or install `pytest` in the same environment. Run a baseline before editing. Automatic checks are optional.
- **Ask AI.** Choose a local service, review the connection and ask a question in the console. You can share the project goal without copying a relay address or key. Sharing starts off. Each request sends one question. Replies do not edit your files.
- **Connect a coding app.** Use [read-only MCP](docs/MCP.md) to share progress with a supported host. A separate chat app can use the [local proxy](docs/CONSOLE.md) if it supports changing its endpoint.

Run `vcpn console` to reopen the controls or `vcpn stop` to stop the service.

## Plan and review a change

From the root of a trusted Python project with `unittest` checks, preview a change using your own function names. For example, in [Mini Shop](examples/mini_shop/plan.json) run

```sh
vcpn start "Fix discount and shipping"
```

Inspect the proposed functions and test names. Repeat the command with the printed `--accept --revision HASH` suffix to save the plan. Keep `.vcpn/` private. Add it to your project's ignore list before committing.

| When you need to… | Run this from the project root |
|---|---|
| See the next task, constraints and checks | `vcpn next` |
| Remember a decision across sessions | `vcpn remember pricing "Apply discounts before shipping"` |
| Give your editor a separate function to change | `vcpn next --draft ../edit.py` |
| See the exact diff and reject out-of-scope changes | `vcpn review ../edit.py` |
| Follow verified steps and blocked work in a browser | `vcpn board` |
| Let an existing host read progress over stdio | [Configure the MCP tools](docs/MCP.md) |

The project board shows which steps are verified and what is still blocked. You can switch between English and Korean.

## Verification

**0.1.0a11 · Windows.** These checks cover installation, behavior and compatibility. The original a11 trial used the same runtime code as this documentation and packaging update.

| Check | Observation |
|---|---|
| Python 3.10.11, 3.11.17 and 3.12.10 | 577/577 tests passed on each version, from source and from the installed wheel. |
| Saved requests | 394/394 replay records matched the reference on source and wheel. This checks consistency without new generations. |
| Windows launcher | Offline install, separate example copies, managed removal and reinstall passed. The example files survived removal. |
| English console screenshots | An intentional edit took the shipping checks from 2/2 to 1/2. Restore returned the source byte for byte. A fresh run passed 2/2. No model was invoked. |
| One live local request in the original a11 trial | Basalt-Ada with Qwen4-35B-A3B Q4 on an RTX 4070. The reply mentioned the small-order fee rule from the project goal, absent from the question. The console counted 72 input and 1,266 output tokens. |
| Browser flow | Four automated checks with a simulated local service, covering source and installed builds at 500 and 1,114 pixels. Narrower layouts remain unverified. |

The live trial used the console’s authenticated controls for goal storage and restore. Browser automation checked the buttons separately. Only the Basalt route received a real model request. This trial did not change existing coding-app settings or measure gains in coding accuracy.

## Historical results

The following **historical builds** used different workloads. The numbers do not measure alpha 11. See the [methods and run data](benchmarks/README.md) for controls, timing and sample limits.

| Build and scope | Observation | Limitation |
|---|---|---|
| 0.1.0a4 · Mini Shop · 8K | Qwen2.5-Coder 7B → Gemma 4 26B in a new process. Zero manual recap characters, earlier code preserved, 4/4 independent checks. | One two-step project. |
| 0.1.0a3.dev1 · TicketDesk · Q4 · 8K | Original → + VCPN completed 9 → 15 of 15 steps. Independent checks rose from 35 → 59 of 60. | One project and seed. Total tokens increased. |
| 0.1.0a6.dev19 · Math100 · Q3 · 32K | Original → + VCPN scored 30.8% → 51.2% (+20.4 percentage points). Mean paired time per solved problem fell 34.1%. | Three runs of the same 100 problems. Total work time and tokens increased. |
| 0.1.0a6.dev19 · Cargo Relay 3D · 32K | **0/12 game completions** across both arms. Q4 dropped from 106 to 104 of 120 independent checks (−1.67 points). | Only one run reached a playable loop. |
| 0.1.0a6.dev22 · selected movement repairs | Against dev19, movement was accepted in 4/5 cases versus 1/5. The retained code gained 12 checks and lost none. | Five selected failures, four distinct starting points. Neither build completed delivery. |
| 0.1.0a6.dev25 · Yeoul Island · Q4 · 32K | Both finished at 19/21 development checks. Original used 16,921 tokens and + VCPN used 20,987. | Two earlier regressions remained in both results. |

## Safety & Scope

- **Checks and recovery.** The watcher detects changes after a save. Existing tests define what it can catch. Local approval persists for this project and environment. Automatic checks can run future edits before you inspect them. Keep a backup, review changes before restoring and use [isolation](docs/ISOLATION.md) for untrusted code. A restore can overwrite edits within snapshot scope.
- **Planning.** Capsule planning uses existing importable functions and `unittest` checks. Use an explicit plan for dependencies beyond simple direct calls. Preview and review do not execute drafts. The experimental [apply workflow](docs/USER_GUIDE_EN.md) requires Hyper-V and a reviewed revision hash. It rechecks prior steps and runs full discovery at the end. Direct edits bypass this gate.
- **Connections.** Approve only local engines you trust. The proxy sees only requests you route through it. Some services require their own credentials. Third-party chat apps may need manual configuration. For Codex, use Python 3.11+ or install the optional TOML reader on 3.10. The base wheel has no required third-party runtime packages. Building from source may download build tools.
- **Privacy and removal.** Keep the console URL, keys, snapshots and `.vcpn/` private. Closing the window may leave the service running. Use `vcpn disconnect` for one project. For this account’s managed a11 connections, use **Uninstall VCPN** in the launcher or `vcpn uninstall` before removing the installation. Plain pip removal skips cleanup. Restore manually entered app addresses yourself. Projects, history, snapshots and the launcher's Python environment remain.
- **Limits.** VCPN does not guarantee automatic project design, integration with every editor, or recovery of accuracy lost to quantization.

[Install and use](docs/USER_GUIDE_EN.md) · [Hyper-V and Basalt](docs/ISOLATION.md) · [Operating boundaries](docs/SECURITY.md) · [Changes](CHANGELOG.md)

## 한국어 요약

AI가 수정한 코드 때문에 이전에 통과한 검사가 깨지면 VCPN이 알려줍니다. 마지막으로 검사를 통과한 파일을 복구하고 다시 확인할 수 있습니다. 프로젝트 목표와 결정, 검증 기록은 세션을 바꿔도 캡슐에 남습니다.

Windows에서는 GitHub의 **Releases → Assets**에서 `VCPN-0.1.0a11-Windows.zip`을 받아 새 폴더에 풀고 **Start VCPN.cmd → 새 예제로 체험하기**를 선택하세요. 도구 연결을 건너뛰고 배송비 검사부터 시작할 수 있습니다. 로컬 검사는 이후 변경도 신뢰할 수 있을 때만 허용하세요.

테스트가 없다면 코딩 도우미에게 “기존 규칙 하나를 지키는 `unittest` 검사 1~2개를 제안해 줘. 앱과 기존 검사는 수정하지 말고 실행 전에 내가 확인할 수 있게 보여줘”라고 요청하세요. 예상 결과가 맞는지 직접 확인하고 안전한 코드에서 첫 통과 기록을 만드세요.

[한국어 콘솔 안내](docs/CONSOLE_KO.md) · [설치와 사용법](docs/USER_GUIDE_KO.md) · [캡슐 진행 화면](docs/board-ko.png)

[Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
