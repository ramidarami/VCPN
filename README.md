<div align="center">

# 🧭 VCPN · Vibe-Coding Progress Navigator

### Catch breaking AI edits. Carry approved project rules into the next session.

> You ask for free shipping over $50. The edit also makes $5 orders free.
> VCPN’s console flags the failed shipping check, lets you restore the passing file, and runs the check again.

`0.1.0a13.dev12` · `Public alpha` · `Python 3.10–3.12 verified` · `Python / JS / TS structural checks` · `Apache-2.0`

[**Download the dev12 wheel**](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev12/vcpn-0.1.0a13.dev12-py3-none-any.whl) · [Quickstart](#quickstart) · [Connect an agent](#connect-an-agent) · [Verification](#verification) · [한국어 설치](#한국어-설치)

</div>

---

## 🧭 How VCPN works

VCPN sits between AI edits and Git commits. Use the **console** to recheck saved changes and restore a passing snapshot, or connect a **coding agent** to get feedback on broken signatures, missing declarations, and stubs against an approved project baseline.

![VCPN project loop from a passing baseline through detection, restore and recheck](docs/diagram-loop.svg)

| 🚨 Regression caught (`2/2 → 1/2`) | 🟢 Restored and verified (`2/2`) |
| --- | --- |
| ![The console flags the failed small-order shipping check](docs/regression.png) | ![The console shows both checks passing after restore](docs/verified.png) |

*The Shipping example uses the local console and two tests. The editor integration also offers structural checks for projects without a test suite.*

### Where it fits

| Manual Git | Agent checkpoints | VCPN |
| --- | --- | --- |
| Record version history at commits. | Resume or restore a workspace within a supported agent. | Surface structural changes after an editor save or run trusted tests from the console. |
| Review diffs and recover files. | Features and scope depend on the agent. | Keep an approved project goal, decisions, and findings available to supported integrations. |

## Quickstart

Download [`vcpn-0.1.0a13.dev12-py3-none-any.whl`](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev12/vcpn-0.1.0a13.dev12-py3-none-any.whl) to a dedicated folder. The [dev12 release](https://github.com/ramidarami/VCPN/releases/tag/v0.1.0a13.dev12) also offers a source ZIP and tarball. Open a terminal in the download folder. The offline demo uses the bundled Shipping example and runs without a model, GPU, or API key.

### Windows PowerShell

Use a PowerShell terminal where `python --version` shows Python 3.10, 3.11, or 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --no-deps .\vcpn-0.1.0a13.dev12-py3-none-any.whl
.\.venv\Scripts\vcpn.exe demo
```

### macOS and Linux

Use a Python 3.10–3.12 installation with `venv` and `pip`. Release and IDE integration checks were run on Windows.

```sh
python3 -m venv .venv
./.venv/bin/python -m pip install --no-index --no-deps ./vcpn-0.1.0a13.dev12-py3-none-any.whl
./.venv/bin/vcpn demo
```

Look for `Revision preserved.` and `Both checks passed (2/2)` in the demo output.

## Connect an agent

From the same install folder on Windows, run the command for the agent you use. Codex works with Python 3.11 or 3.12 out of the box. On Python 3.10, install its optional TOML reader (`tomli`).

```powershell
# Claude Code
.\.venv\Scripts\vcpn.exe plugin install --host claude-code

# Codex
.\.venv\Scripts\vcpn.exe plugin install --host codex
```

1. Restart the agent and open a reviewed project copy. In Codex, review the installed hooks in `/hooks` before approving them.
2. Send `VCPN register: Preserve the existing public interfaces` as a separate message to register the goal and supported structure. Review the proposed reference before approving a new baseline.
3. After an edit, review any feedback. With the project registered, the hook can report a changed interface and the approved signature so the agent can recheck its edit.

JS/TS structural checks use the bundled parser and require Node.js 20+ on PATH. Python checks can run without Node.js. Type checking and runtime behavior require separate checks. [Codex install and removal guide](https://github.com/ramidarami/VCPN/blob/v0.1.0a13.dev12/docs/CODEX_PLUGIN.md) · [Structural Guard walkthrough](https://github.com/ramidarami/VCPN/blob/v0.1.0a13.dev12/docs/STRUCTURAL_GUARD.md)

## 🔁 Different Models. One Destination.

![Project information shared across local tools using a VCPN capsule](docs/diagram-handoff.svg)

- **Read-only MCP:** Share checked project status through a supported stdio client. [MCP setup](docs/MCP.md)
- **Local proxy:** Route a supported Ollama, Basalt, or OpenAI-compatible endpoint through the local console. Relevant project context can be added ahead of the newest user message. [Console and proxy setup](docs/CONSOLE.md)
- **Project record:** Store the approved goal, decisions, and next task locally so later sessions can resume with that context.

## Verification

| dev12 check | Result |
| --- | --- |
| Source regression suite | **696/696** each on Python **3.10.11, 3.11.17, and 3.12.10** |
| Installed wheel and stored replay | **13/13** focused installed-wheel checks on Windows Python 3.12.10. **394/394** stored request records matched in offline replay. |
| Native Claude Code 2.1.319 on Windows | A valid TSX save passed. A changed prop signature generated feedback in the next request. After a scripted correction, the finding cleared. |
| Claude hook removal | A pre-existing hook ran before and after removal. Settings values were restored. JSON formatting can change. |

The native Claude Code check used scripted responses on localhost to exercise the actual client and its hooks. The check measures feedback delivery and cleanup. It leaves real-model repair quality unmeasured.

<details>
<summary><b>📊 Historical benchmarks and limits</b></summary>

These measurements belong to earlier builds. [Benchmark conditions and results](benchmarks/README.md)

| Build and scope | Observation | Limitation |
| --- | --- | --- |
| `0.1.0a4` · Mini Shop · 8K | Qwen2.5-Coder 7B → Gemma 4 26B in a new process with **0** manual recap characters and **4/4** independent checks. | One two-step project. |
| `0.1.0a3.dev1` · TicketDesk · Q4 · 8K | Steps **9 → 15/15**, independent checks **35 → 59/60**. | One project and seed. Token use increased. |
| `0.1.0a6.dev19` · Math100 · Q3 · 32K | Score **30.8% → 51.2%**. Mean paired time per solved problem decreased **34.1%**. | Three runs of the same 100 problems. Total work time and tokens increased. |
| `0.1.0a6.dev19` · Cargo Relay 3D · 32K | **0/12** game completions across both arms. Q4 checks **106 → 104/120**. | Only one run reached a playable loop. |
| `0.1.0a6.dev22` · Movement repairs | Accepted in **4/5** vs **1/5** for dev19, with **12** additional checks and **0** lost. | Five selected failures. Neither build completed delivery in this comparison. |
| `0.1.0a6.dev25` · Yeoul Island · Q4 · 32K | Both passed **19/21** development checks. Tokens **16,921 → 20,987** with VCPN. | Two regressions remained in both arms. |

</details>

<details>
<summary><b>🔒 Safety, scope, and removal</b></summary>

- **Console checks.** Local tests execute with your account permissions. Enable them only for trusted work. A snapshot restore can overwrite edits in its scope. Review the files before restoring.
- **Editor hooks.** Hooks report findings for supported files and let the agent edit. The console handles snapshot restoration separately.
- **Removal.** From an enrolled project run `vcpn plugin disconnect`. Remove the hook using the same environment with `vcpn plugin remove --host claude-code` or `vcpn plugin remove --host codex`. Restart the agent. Local snapshots can remain.

[Operating boundaries](docs/SECURITY.md) · [Hyper-V isolation](docs/ISOLATION.md) · [Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

</details>

---

## 한국어 설치

**AI가 코드를 저장한 뒤, 기존 호출 규약이나 규칙이 깨졌는지 확인하세요.** 코딩 에이전트 훅은 승인한 구조와 달라진 지점을 알려줍니다. 콘솔에서는 테스트 실패를 확인하고 통과 파일로 복원한 뒤 다시 검사할 수 있습니다.

1. [dev12 휠 다운로드](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev12/vcpn-0.1.0a13.dev12-py3-none-any.whl)를 눌러 새 폴더에 저장합니다. [dev12 릴리스](https://github.com/ramidarami/VCPN/releases/tag/v0.1.0a13.dev12)에서 소스 ZIP과 tar.gz도 받을 수 있습니다.
2. 내려받은 폴더에서 PowerShell을 엽니다. `python --version`으로 3.10, 3.11, 3.12 중 하나인지 확인합니다.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --no-index --no-deps .\vcpn-0.1.0a13.dev12-py3-none-any.whl
   .\.venv\Scripts\vcpn.exe demo
   ```

3. `Both checks passed (2/2)`가 나오면 오프라인 예제 검증이 끝난 겁니다. macOS·Linux는 위 [가상환경 설치 명령](#macos-and-linux)을 사용하세요.
4. Claude Code 또는 Codex에 연결하려면 같은 폴더에서 위 [에이전트 설치 명령](#connect-an-agent) 중 사용하는 도구의 명령을 실행하세요. 에이전트를 다시 열고 프로젝트 사본에서 `VCPN 등록 승인: 기존 공개 인터페이스 유지`를 별도 메시지로 보냅니다.

JavaScript와 TypeScript 구조 검사에는 Node.js 20 이상이 필요합니다. Windows의 실제 Claude Code에서 정상 TSX 저장, 시그니처 위반 알림, 수정 후 경고 해제와 훅 제거를 확인했습니다.

[한국어 콘솔 안내](docs/CONSOLE_KO.md) · [Codex 한국어 시작 안내](https://github.com/ramidarami/VCPN/blob/v0.1.0a13.dev12/docs/CODEX_PLUGIN.md#한국어로-시작하기) · [캡슐 진행 화면](docs/board-ko.png)

