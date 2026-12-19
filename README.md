<div align="center">

# 🧭 VCPN · Vibe-Coding Progress Navigator

### Catch breaking AI edits. Carry approved project rules into the next session.

> You ask for free shipping over $50. The edit also makes $5 orders free.
> VCPN’s console flags the failed shipping check, lets you restore the passing file, and runs the check again.

`0.1.0a13.dev13` · `Public alpha` · `Python 3.10–3.12 verified` · `Python / JS / TS structural checks` · `Apache-2.0`

[**Download the dev13 wheel**](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev13/vcpn-0.1.0a13.dev13-py3-none-any.whl) · [Quickstart](#quickstart) · [Connect an agent](#connect-an-agent) · [Verification](#verification) · [한국어 설치](#한국어-설치)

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

Download [`vcpn-0.1.0a13.dev13-py3-none-any.whl`](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev13/vcpn-0.1.0a13.dev13-py3-none-any.whl) to a dedicated folder. The [dev13 release](https://github.com/ramidarami/VCPN/releases/tag/v0.1.0a13.dev13) also offers a source ZIP and tarball. Open a terminal in the download folder. The offline demo uses the bundled Shipping example and runs without a model, GPU, or API key.

### Windows PowerShell

Use a PowerShell terminal where `python --version` shows Python 3.10, 3.11, or 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --no-deps .\vcpn-0.1.0a13.dev13-py3-none-any.whl
.\.venv\Scripts\vcpn.exe demo
```

### macOS and Linux

Use a Python 3.10–3.12 installation with `venv` and `pip`. Release and IDE integration checks were run on Windows.

```sh
python3 -m venv .venv
./.venv/bin/python -m pip install --no-index --no-deps ./vcpn-0.1.0a13.dev13-py3-none-any.whl
./.venv/bin/vcpn demo
```

Look for `Revision preserved.` and `Both checks passed (2/2)` in the demo output.

For the console, open a reviewed project copy with `vcpn --project PATH setup` in the activated environment. With no tests, approve the files you want to compare. A structural match cannot confirm that a calculation or UI still works.

## Connect an agent

If you have an older plugin, remove its hooks using its original environment first. From the new install folder on Windows, run the command for the agent you use. Codex works with Python 3.11 or 3.12 out of the box. On Python 3.10, install its optional TOML reader (`tomli`).

```powershell
# Claude Code
.\.venv\Scripts\vcpn.exe plugin install --host claude-code

# Codex
.\.venv\Scripts\vcpn.exe plugin install --host codex
```

1. Stop the project console before enrolling. Restart the agent and open a reviewed project copy. In Codex, review the installed hooks in `/hooks` before approving them.
2. Send `VCPN register: Preserve the existing public interfaces` as a separate message to register the goal and supported structure. Registration snapshots supported existing files locally, including uncommitted files. For an empty folder, approve the first reference separately.
3. After an edit, review any feedback. With the project registered, the hook can report a changed interface and the approved signature so the agent can recheck its edit.

JS/TS structural checks use the bundled parser and require Node.js 20+ on PATH. Python checks can run without Node.js. Type checking and runtime behavior require separate checks. [Codex install and removal guide](https://github.com/ramidarami/VCPN/blob/v0.1.0a13.dev13/docs/CODEX_PLUGIN.md) · [Structural Guard walkthrough](https://github.com/ramidarami/VCPN/blob/v0.1.0a13.dev13/docs/STRUCTURAL_GUARD.md)

## 🔁 Different Models. One Destination.

![Project information shared across local tools using a VCPN capsule](docs/diagram-handoff.svg)

- **Read-only MCP:** Share checked project status through a supported stdio client. [MCP setup](docs/MCP.md)
- **Local proxy:** Route a supported Ollama, Basalt, or OpenAI-compatible endpoint through the local console. Relevant project context can be added ahead of the newest user message. [Console and proxy setup](docs/CONSOLE.md)
- **Project record:** Store the approved goal, decisions, and next task locally so later sessions can resume with that context.

Existing private console notes stay separate. In a new enrollment, the console reads the same record as the plugin and asks before saving shared changes. Only enable relay context for a trusted local endpoint. The relevance filter can make mistakes.

## Verification

| Windows check | What passed |
| --- | --- |
| Python 3.10.11, 3.11.17 and 3.12.10 | **711/711** source tests per interpreter. An offline replay reproduced **394/394** stored records. This is a consistency check, not an accuracy score. |
| Fresh installation | The wheel installed offline. The Shipping demo preserved the revision and passed both checks. |
| Codex and Claude Code | Codex plugin registration and removal in a separate profile. In the Claude Code client, a valid TSX edit stayed clear, a broken signature produced feedback and the correction cleared it. |
| Handoff and cleanup | Local MCP and relay checks used a disposable project. Removal restored untouched Claude settings byte for byte. Reinstalling left the project unregistered. |

The client check used scripted responses on localhost. It measures feedback delivery. Model accuracy, speed and token savings remain unmeasured for this build. The [historical benchmarks](benchmarks/README.md) cover other builds.

<details>
<summary><b>🔒 Safety, scope, and removal</b></summary>

- **Console checks.** Local tests execute with your account permissions. Enable them only for trusted work. A snapshot restore can overwrite edits in its scope. Review the files before restoring. Structural recovery restores the whole selected file, including unrelated changes in it.
- **Editor hooks.** Hooks report findings for supported files and let the agent edit. The console handles snapshot restoration separately.
- **Disconnect one project.** With the environment active, run `vcpn disconnect` in its root to stop the service and revoke agent enrollment. This clears the enrolled goal and notes. Existing private console notes and snapshots remain.
- **Uninstall.** Run `python -m vcpn uninstall` in the original environment and user profile to clean up this version’s managed registrations before removing the package. Restart agents. Reverse manual endpoint edits and exported configurations yourself. Direct pip removal skips cleanup.

[Operating boundaries](docs/SECURITY.md) · [Hyper-V isolation](docs/ISOLATION.md) · [Apache-2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

</details>

---

## 한국어 설치

**AI가 코드를 저장한 뒤, 기존 호출 규약이나 규칙이 깨졌는지 확인하세요.** 코딩 에이전트 훅은 승인한 구조와 달라진 지점을 알려줍니다. 콘솔에서는 테스트 실패를 확인하고 통과 파일로 복원한 뒤 다시 검사할 수 있습니다.

1. [dev13 휠 다운로드](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev13/vcpn-0.1.0a13.dev13-py3-none-any.whl)를 눌러 새 폴더에 저장합니다. [dev13 릴리스](https://github.com/ramidarami/VCPN/releases/tag/v0.1.0a13.dev13)에서 소스 ZIP과 tar.gz도 받을 수 있습니다.
2. 내려받은 폴더에서 PowerShell을 엽니다. `python --version`으로 3.10, 3.11, 3.12 중 하나인지 확인합니다.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --no-index --no-deps .\vcpn-0.1.0a13.dev13-py3-none-any.whl
   .\.venv\Scripts\vcpn.exe demo
   ```

3. `Both checks passed (2/2)`가 나오면 오프라인 예제 검증이 끝난 겁니다. macOS·Linux는 위 [가상환경 설치 명령](#macos-and-linux)을 사용하세요.
4. Claude Code 또는 Codex에 연결하려면 같은 폴더에서 위 [에이전트 설치 명령](#connect-an-agent) 중 사용하는 도구의 명령을 실행하세요. 에이전트를 다시 열고 프로젝트 사본에서 `VCPN 등록 승인: 기존 공개 인터페이스 유지`를 별도 메시지로 보냅니다.

등록하기 전에는 프로젝트 콘솔을 종료하세요. 기존 버전의 훅은 이전 설치 환경에서 먼저 제거하세요. 새로 등록하면 콘솔과 에이전트가 목표·결정·다음 작업을 함께 읽습니다. 등록 전에 작성한 개인 메모는 분리해 둡니다.

활성화한 가상환경에서 `vcpn disconnect`를 실행하면 현재 폴더의 에이전트 등록과 공유 메모가 해제됩니다. 설치한 환경과 사용자 프로필에서 `python -m vcpn uninstall`을 실행하면 이 버전의 관리형 연결과 패키지가 제거됩니다. 백업은 남습니다. 수동으로 입력한 주소와 내보낸 설정은 직접 정리하세요.

JavaScript와 TypeScript 구조 검사에는 Node.js 20 이상이 필요합니다. 구조 복구는 선택한 파일 전체를 덮어쓰므로 같은 파일에 다른 수정이 있는지 먼저 확인하세요. Windows의 실제 Claude Code에서 정상 TSX 저장, 시그니처 위반 알림, 수정 후 경고 해제와 훅 제거를 확인했습니다. 응답을 미리 정해 둔 연동 검사이며 모델의 수복 성능은 측정하지 않았습니다.

[한국어 콘솔 안내](docs/CONSOLE_KO.md) · [Codex 한국어 시작 안내](https://github.com/ramidarami/VCPN/blob/v0.1.0a13.dev13/docs/CODEX_PLUGIN.md#한국어로-시작하기) · [캡슐 진행 화면](docs/board-ko.png)

