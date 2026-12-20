<div align="center">

# 🧭 VCPN · Vibe-Coding Progress Navigator

### Keep project decisions across coding sessions. Catch broken contracts after a save.

Connect Codex or Claude Code to a local record of your project. Review changes to Python, JavaScript and TypeScript even before you have tests.

`0.1.0a13.dev18` · [Pre-release](https://github.com/ramidarami/VCPN/releases/tag/v0.1.0a13.dev18) · `Python / JS / TS structural checks` · `Apache-2.0`

**[Download the wheel](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev18/vcpn-0.1.0a13.dev18-py3-none-any.whl)** · [Quickstart](#quickstart) · [Connect an agent](#connect-an-agent) · [Verification](#verification) · [한국어 설치](#한국어-설치)

</div>

---

## 🧭 How VCPN works

VCPN compares saves with a project snapshot you approve. Connect **Codex or Claude Code** to carry the goal and decisions across sessions and review changes even without tests. The **console** can also run trusted Python tests and restore a passing snapshot.

**Example** · You ask for a display option. The edit drops a parameter in one file and hardcodes the input in another.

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

Download [`vcpn-0.1.0a13.dev18-py3-none-any.whl`](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev18/vcpn-0.1.0a13.dev18-py3-none-any.whl) to a new folder outside your project. Open a terminal there. The offline demo uses the bundled Shipping example and runs without a model, GPU, or API key.

[SHA-256 checksums](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev18/SHA256SUMS) · [Source ZIP](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev18/VCPN-0.1.0a13.dev18-source.zip) · [Python source distribution](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev18/vcpn-0.1.0a13.dev18.tar.gz)

If you already use the plugin, [remove the old hooks from their original environment](#connect-an-agent) before switching.

### Windows PowerShell

Use a PowerShell terminal where `python --version` shows Python 3.10, 3.11, or 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --no-deps .\vcpn-0.1.0a13.dev18-py3-none-any.whl
.\.venv\Scripts\vcpn.exe demo
```

### macOS and Linux

Use a Python 3.10–3.12 installation with `venv` and `pip`. Release and IDE integration checks were run on Windows.

```sh
python3 -m venv .venv
./.venv/bin/python -m pip install --no-index --no-deps ./vcpn-0.1.0a13.dev18-py3-none-any.whl
./.venv/bin/vcpn demo
```

Look for `Revision preserved.` and `Both checks passed (2/2)` in the demo output.

For the console, open a reviewed project copy with `vcpn --project PATH setup` in the activated environment. With no tests, approve the files you want to compare. A structural match cannot confirm that a calculation or UI still works.

## Connect an agent

From the new install folder on Windows, run only the command for your agent. Codex works with Python 3.11 or 3.12 out of the box. On Python 3.10, install its optional TOML reader (`tomli`).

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

## Verification

| Windows checks for `0.1.0a13.dev18` | What they cover |
| --- | --- |
| Python 3.10.11, 3.11.17 and 3.12.10 | 751/751 regression tests passed on each installed wheel. Offline replay matched 394 archived records. |
| Fresh installation | The wheel installed offline. The Shipping demo preserved the revision and passed both checks. |
| Codex and Claude Code | Codex CLI installed five hooks and switched environments after removal. Claude Code used a temporary custom profile and scripted local responses to verify feedback and cleanup. |
| Handoff and cleanup | Local MCP and relay checks used a disposable project. Removal restored untouched Claude settings byte for byte. Reinstalling left the project unregistered. |

**Scope.** JS/TS checks compare supported changes in approved files. A new optional field can trigger a warning, and some indirect calls or arithmetic changes can pass unnoticed. Check behavior separately. These checks used stored examples and scripted replies. Model repair rates, latency and token savings for this release remain unmeasured.

[How verification works](docs/STRUCTURAL_GUARD.md#boundaries) · [Project tests and console workflow](docs/USER_GUIDE_EN.md)

<details>
<summary><b>🔒 Safety, scope, and removal</b></summary>

- **Console checks.** Local tests execute with your account permissions. Enable them only for trusted work. Selective recovery replaces one eligible, undecorated top-level Python function with its approved version. Edits inside that function are replaced. Edits elsewhere in the file stay in place. The separate whole-file option still replaces all edits in that file. Neither option runs functional tests.
- **Editor hooks.** Hooks report findings for supported files and let the agent edit. The console handles snapshot restoration separately.
- **Disconnect one project.** With the environment active, run `vcpn disconnect` in its root to stop the service and revoke agent enrollment. This clears the enrolled goal and notes. Existing private console notes and snapshots remain.
- **Uninstall.** Run `python -m vcpn uninstall` in the original environment and user profile. It cleans up managed integrations and removes the package. Add `--keep-package` to disconnect all managed projects and integrations and keep VCPN installed. Restart agents. Reverse manual endpoint edits and exported configurations yourself. Direct pip removal skips cleanup.

[Operating boundaries](docs/SECURITY.md) · [Hyper-V isolation](docs/ISOLATION.md) · [Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

</details>

---

## 한국어 설치

**AI가 코드를 저장한 뒤, 기존 호출 규약이나 규칙이 깨졌는지 확인하세요.** 코딩 에이전트 훅은 승인한 구조와 달라진 지점을 알려줍니다. 콘솔에서는 테스트 실패를 확인하고 통과 파일로 복원한 뒤 다시 검사할 수 있습니다.

1. [dev18 프리릴리스](https://github.com/ramidarami/VCPN/releases/tag/v0.1.0a13.dev18)에서 [`vcpn-0.1.0a13.dev18-py3-none-any.whl`](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev18/vcpn-0.1.0a13.dev18-py3-none-any.whl)을 프로젝트 밖 새 폴더에 저장하세요. [SHA-256 확인](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev18/SHA256SUMS)
2. 내려받은 폴더에서 PowerShell을 엽니다. `python --version`으로 3.10, 3.11, 3.12 중 하나인지 확인합니다.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --no-index --no-deps .\vcpn-0.1.0a13.dev18-py3-none-any.whl
   .\.venv\Scripts\vcpn.exe demo
   ```

3. `Revision preserved.`와 `Both checks passed (2/2)`가 나오면 오프라인 예제 검증이 끝난 겁니다. macOS·Linux는 위 [가상환경 설치 명령](#macos-and-linux)을 사용하세요.
4. Claude Code 또는 Codex에 연결하려면 같은 폴더에서 [사용하는 도구의 설치 명령](#connect-an-agent)만 실행하세요. Codex는 Python 3.11 또는 3.12를 권장합니다. 3.10에서는 `tomli`를 추가로 설치하세요. 에이전트를 다시 열고 프로젝트 사본에서 `VCPN 등록 승인: 기존 공개 인터페이스 유지`를 별도 메시지로 보냅니다.

등록하기 전에는 프로젝트 콘솔을 종료하세요. 새로 등록하면 콘솔과 에이전트가 목표·결정·다음 작업을 함께 읽습니다. 등록 전에 작성한 개인 메모는 분리해 둡니다.

교체 설치 시에는 이전 환경에서 등록한 도구에 맞춰 `vcpn plugin remove --host codex` 또는 `vcpn plugin remove --host claude-code`를 실행하고, 새 환경에서 설치합니다. 동일한 사용자 프로필과 저장소를 유지하세요. Codex의 기존 카탈로그는 보존됩니다. Claude Code의 사용자 지정 프로필은 제거와 설치 모두 같은 `CLAUDE_CONFIG_DIR`을 사용하세요.

설치한 환경과 사용자 프로필에서 `python -m vcpn uninstall`을 실행하면 관리형 연결과 패키지가 제거됩니다. `--keep-package`를 붙이면 관리형 설정과 연결만 정리합니다. 현재 프로젝트만 해제하려면 해당 폴더에서 `vcpn disconnect`를 실행하세요. 백업은 남습니다. 수동으로 입력한 주소와 내보낸 설정은 직접 정리하세요.

JavaScript와 TypeScript 구조 검사에는 Node.js 20 이상이 필요합니다. [두 파일 실습](docs/STRUCTURAL_GUARD.md#review-two-files)에서 테스트와 모델 없이 선언과 호출부가 함께 표시되는지 확인할 수 있습니다. 입력을 상수로 바꾼 경우와 비교 경계 변경은 검토 의견으로 전달합니다. 의도된 수정이라면 유지하세요. 일부 정상 변경이 경고로 표시되거나 간접 호출과 계산 오류를 놓칠 수 있습니다. Windows에서 Python 세 버전별 설치본 검사 751건을 모두 통과했습니다. 저장된 코드와 고정 응답으로 진단 전달을 확인했으며, 실모델 수복률과 시간·토큰 절감은 미측정입니다.

콘솔의 **이 함수만 복구**는 지원하는 Python 최상위 함수에만 표시됩니다. 데코레이터가 있는 함수와 클래스 메서드는 제외됩니다. 선택한 함수 내부의 편집은 승인본으로 교체하고 같은 파일의 다른 편집은 보존합니다. 파일 복구를 선택하면 파일 전체가 교체됩니다.

[한국어 콘솔 안내](docs/CONSOLE_KO.md) · [Codex 한국어 시작 안내](docs/CODEX_PLUGIN.md#한국어로-시작하기) · [캡슐 진행 화면](docs/board-ko.png)

