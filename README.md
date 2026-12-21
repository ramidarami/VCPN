<div align="center">

# 🧭 VCPN · Vibe-Coding Progress Navigator

### Show your coding agent what changed on both sides of a call.

> You ask for a new display option. The edit also drops a parameter in one module and replaces the caller's input with a constant in another.
> VCPN shows the agent the approved declaration and the changed call site. You decide which changes belong.

`0.1.0a13.dev20` · [Pre-release](https://github.com/ramidarami/VCPN/releases/tag/v0.1.0a13.dev20) · `Python / JS / TS structural checks` · `Apache-2.0`

[Quickstart](#quickstart) · [Connect an agent](#connect-an-agent) · [Verification](#verification) · [한국어 설치](#한국어-설치)

</div>

---

## 🧭 How VCPN works

VCPN compares saves with a project snapshot you approve. Connect **Codex or Claude Code** to carry the goal and decisions across sessions and review changes even without tests. The **console** can also run trusted Python tests and restore a passing snapshot.

**What reaches the agent** · Example from a two-file JavaScript edit

| Location | Approved | Saved | Feedback |
| --- | --- | --- | --- |
| `size.ts` | `resize(w, ratio = 4)` | `resize(w)` | Check the changed signature |
| `page.mjs` | `resize(w, ratio)` | `resize(w, [literal])` | Review whether replacing the input was intentional |

The agent receives both paths. The literal is masked. Review notes alone never force another turn. The plugin does not write the repair. [Try it without a model](docs/STRUCTURAL_GUARD.md#review-two-files)

![VCPN project loop from a passing baseline through detection, restore and recheck](docs/diagram-loop.svg)

| 🚨 Regression caught (`2/2 → 1/2`) | 🟢 Restored and verified (`2/2`) |
| --- | --- |
| ![The console flags the failed small-order shipping check](docs/regression.png) | ![The console shows both checks passing after restore](docs/verified.png) |

*The Shipping example uses the local console and two tests. The editor integration also offers structural checks for projects without a test suite.*

### Where it fits

| Manual Git | Agent checkpoints | VCPN |
| --- | --- | --- |
| Record version history at commits. | Resume or restore a workspace within a supported agent. | Surface structural changes after an editor save or run trusted tests from the console. |
| Review diffs and recover changes. | Features and scope depend on the agent. | Restore a flagged Python function from an approved snapshot while preserving neighboring edits, and keep project decisions available to supported integrations. |

## Quickstart

### Windows one-click setup

Download and double-click the [Windows x64 installer](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/VCPN-0.1.0a13.dev20-Windows-x64-Setup.exe). It installs for your Windows user and runs the offline Shipping demo automatically. Python comes with the installer. Choose **Connect Codex** or **Connect Claude Code** if you use either tool. Run the same installer and choose **Uninstall** to restore managed connections. [Windows setup guide](docs/WINDOWS_SETUP.md)

### Install from the Python wheel

Download the [Python wheel](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/vcpn-0.1.0a13.dev20-py3-none-any.whl) into a fresh folder and open a terminal there. The offline demo uses the bundled Shipping example and runs without a model, GPU, or API key.

[SHA-256 checksums](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/SHA256SUMS) · [Source ZIP](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/VCPN-0.1.0a13.dev20-source.zip) · [Source distribution](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/vcpn-0.1.0a13.dev20.tar.gz)

#### Windows PowerShell

Use a PowerShell terminal where `python --version` shows Python 3.10, 3.11, or 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --no-deps .\vcpn-0.1.0a13.dev20-py3-none-any.whl
.\.venv\Scripts\vcpn.exe demo
```

#### macOS and Linux

Use a Python 3.10–3.12 installation with `venv` and `pip`. Release and IDE integration checks were run on Windows.

```sh
python3 -m venv .venv
./.venv/bin/python -m pip install --no-index --no-deps ./vcpn-0.1.0a13.dev20-py3-none-any.whl
./.venv/bin/vcpn demo
```

Look for `Revision preserved.` and `Both checks passed (2/2)` in the demo output.

For the console, open a reviewed project copy with `vcpn --project PATH setup` in the activated environment. With no tests, approve the files you want to compare. A structural match cannot confirm that a calculation or UI still works.

## Connect an agent

If you have an older plugin, remove its hooks using its original environment first. From the new install folder on Windows, run the command for the agent you use. Codex works with Python 3.11 or 3.12 out of the box. On Python 3.10, install its optional TOML reader (`tomli`).

**Upgrading** · In the previous environment, run `vcpn plugin remove --host codex` or `vcpn plugin remove --host claude-code` for each installed host. Keep the same user profile and private store. Install from the new environment using the commands below. Codex leaves an unmodified prior catalogue in place. If a catalogue has local edits, review them before proceeding. For Claude Code, keep the intended `CLAUDE_CONFIG_DIR` active during both operations. [Profile and recovery details](docs/CODEX_PLUGIN.md)

```powershell
# Claude Code
.\.venv\Scripts\vcpn.exe plugin install --host claude-code

# Codex
.\.venv\Scripts\vcpn.exe plugin install --host codex
```

1. Stop the project console before enrolling. Restart the agent and open a reviewed project copy. In Codex, review the installed hooks in `/hooks` before approving them.
2. Send `VCPN register: Preserve the existing public interfaces` as a separate message to register the goal and supported structure. Registration snapshots supported existing files locally, including uncommitted files. For an empty folder, approve the first reference separately.
3. After an edit, review any feedback. With the project registered, the hook can report a changed interface and the approved signature so the agent can recheck its edit.

JS/TS structural checks use the bundled parser and require Node.js 20+ on PATH. Python checks can run without Node.js. Type checking and runtime behavior require separate checks. [Codex install and removal guide](docs/CODEX_PLUGIN.md) · [Structural Guard walkthrough](docs/STRUCTURAL_GUARD.md)

## 🔁 Different Models. One Destination.

![Project information shared across local tools using a VCPN capsule](docs/diagram-handoff.svg)

- **Read-only MCP:** Share checked project status through a supported stdio client. [MCP setup](docs/MCP.md)
- **Local proxy:** Route a supported Ollama, Basalt, or OpenAI-compatible endpoint through the local console. Relevant project context can be added ahead of the newest user message. [Console and proxy setup](docs/CONSOLE.md)
- **Project record:** Store the approved goal, decisions, and next task locally so later sessions can resume with that context.

Existing private console notes stay separate. In a new enrollment, the console reads the same record as the plugin and asks before saving shared changes. Only enable relay context for a trusted local endpoint. The relevance filter can make mistakes.

## Check rejection contracts

Use the optional Hyper-V check to exercise developer-approved failure cases and compare passing development checks between an approved Python project and a candidate. [Register a contract and compare two revisions](docs/REJECTION_CONTRACT.md)

## Verification

| Windows dev20 checks | What they cover |
| --- | --- |
| Windows one-click setup | The bundled Python ran the offline demo in a fresh per-user install. Opt-in agent connection and removal were checked with temporary Windows profiles. |
| Fresh installation | The wheel installed offline. The Shipping demo preserved the revision and passed both checks. |
| Codex and Claude Code | Hook installation, feedback payloads, and removal in temporary profiles. |
| Handoff and cleanup | Local MCP and relay checks used a disposable project. Removal restored untouched Claude settings byte for byte. Reinstalling left the project unregistered. |

**What this evidence means.** The new JS/TS diagnostics were checked against saved revisions without generating new answers. This establishes which differences the plugin reports. Model repair rates, latency and token savings for this build remain unmeasured. A clean structural check leaves runtime behavior unverified.

Earlier Python real-model comparisons used Codex with Qwen Q4 on a local engine. On nine development projects, dev7 went from 78/108 to 103/108 independent checks (+23.15 percentage points). On two unseen projects, dev9 and the Git diff control both reached 28/28. Dev9 used 17.5% fewer tokens and took 6.87 seconds longer end to end. See [conditions and limitations](benchmarks/README.md#a13-python-plugin-comparisons).

<details>
<summary><b>🔒 Safety, scope, and removal</b></summary>

- **Console checks.** Local tests execute with your account permissions. Enable them only for trusted work. Structural recovery can restore an eligible Python function and retain edits elsewhere in the file. The separate whole-file option still replaces all edits in that file. Neither option runs functional tests.
- **Editor hooks.** Hooks report findings for supported files and let the agent edit. The console handles snapshot restoration separately.
- **Disconnect one project.** With the environment active, run `vcpn disconnect` in its root to stop the service and revoke agent enrollment. This clears the enrolled goal and notes. Existing private console notes and snapshots remain.
- **Uninstall.** Run `python -m vcpn uninstall` in the original environment and user profile. It cleans up managed integrations and removes the package. Add `--keep-package` to disconnect all managed projects and integrations and keep VCPN installed. Restart agents. Reverse manual endpoint edits and exported configurations yourself. Direct pip removal skips cleanup.

[Operating boundaries](docs/SECURITY.md) · [Hyper-V isolation](docs/ISOLATION.md) · [Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

</details>

---

## 한국어 설치

**AI가 코드를 저장한 뒤, 기존 호출 규약이나 규칙이 깨졌는지 확인하세요.** 코딩 에이전트 훅은 승인한 구조와 달라진 지점을 알려줍니다. 콘솔에서는 테스트 실패를 확인하고 통과 파일로 복원한 뒤 다시 검사할 수 있습니다.

**Windows에서 바로 체험하기** · [Windows x64 설치기](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/VCPN-0.1.0a13.dev20-Windows-x64-Setup.exe)를 두 번 누르면 현재 사용자에게 설치되고 오프라인 데모가 실행됩니다. Codex·Claude Code는 사용할 때만 선택해서 연결하세요. 제거할 때는 같은 설치기의 **제거** 버튼을 사용하세요. [Windows 설치·제거 안내](docs/WINDOWS_SETUP_KO.md)

**기존 Python 환경에 휠로 설치하는 경우**

1. [설치 휠](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/vcpn-0.1.0a13.dev20-py3-none-any.whl)을 새 폴더에 저장하세요. [SHA-256 체크섬](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev20/SHA256SUMS)
2. 내려받은 폴더에서 PowerShell을 엽니다. `python --version`으로 3.10, 3.11, 3.12 중 하나인지 확인합니다.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --no-index --no-deps .\vcpn-0.1.0a13.dev20-py3-none-any.whl
   .\.venv\Scripts\vcpn.exe demo
   ```

3. `Both checks passed (2/2)`가 나오면 오프라인 예제 검증이 끝난 겁니다. macOS·Linux는 위 [가상환경 설치 명령](#macos-and-linux)을 사용하세요.
4. Claude Code 또는 Codex에 연결하려면 같은 폴더에서 위 [에이전트 설치 명령](#connect-an-agent) 중 사용하는 도구의 명령을 실행하세요. 에이전트를 다시 열고 프로젝트 사본에서 `VCPN 등록 승인: 기존 공개 인터페이스 유지`를 별도 메시지로 보냅니다.

등록하기 전에는 프로젝트 콘솔을 종료하세요. 기존 버전의 훅은 이전 설치 환경에서 먼저 제거하세요. 새로 등록하면 콘솔과 에이전트가 목표·결정·다음 작업을 함께 읽습니다. 등록 전에 작성한 개인 메모는 분리해 둡니다.

교체 설치 시에는 이전 환경에서 등록한 도구에 맞춰 `vcpn plugin remove --host codex` 또는 `vcpn plugin remove --host claude-code`를 실행하고, 새 환경에서 설치합니다. 동일한 사용자 프로필과 저장소를 유지하세요. Codex의 기존 카탈로그는 보존됩니다. Claude Code의 사용자 지정 프로필은 제거와 설치 모두 같은 `CLAUDE_CONFIG_DIR`을 사용하세요.

설치한 환경과 사용자 프로필에서 `python -m vcpn uninstall`을 실행하면 관리형 연결과 패키지가 제거됩니다. `--keep-package`를 붙이면 관리형 설정과 연결만 정리합니다. 현재 프로젝트만 해제하려면 해당 폴더에서 `vcpn disconnect`를 실행하세요. 백업은 남습니다. 수동으로 입력한 주소와 내보낸 설정은 직접 정리하세요.

JavaScript와 TypeScript 구조 검사에는 Node.js 20 이상이 필요합니다. [두 파일 실습](docs/STRUCTURAL_GUARD.md#review-two-files)에서 테스트와 모델 없이 선언과 호출부가 함께 표시되는지 확인할 수 있습니다. 입력을 상수로 바꾼 경우와 비교 경계 변경은 검토 의견으로 전달합니다. 의도된 수정이라면 유지하세요. 이번 후보는 저장된 코드로 진단을 확인했습니다. 실모델 수복률과 시간·토큰 절감은 미측정입니다.

콘솔에 **이 함수만 복구**가 표시되면 해당 Python 함수만 승인본으로 되돌리고 같은 파일의 다른 편집은 보존합니다. 파일 복구를 선택하면 파일 전체가 교체됩니다.

[한국어 콘솔 안내](docs/CONSOLE_KO.md) · [Codex 한국어 시작 안내](docs/CODEX_PLUGIN.md#한국어로-시작하기) · [캡슐 진행 화면](docs/board-ko.png)

