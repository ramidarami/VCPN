# VCPN for local Codex sessions

## Switching environments

Remove the integration with the old environment and profile first. After removal, an unchanged generated catalogue can remain in the private store. VCPN verifies its contents before creating a separate catalogue for a different build or Python path. A live registration, conflicting profile or locally modified catalogue needs review. Do not delete the private store to force an upgrade.

Claude Code user hooks follow the absolute local directory in `CLAUDE_CONFIG_DIR` if supplied. If you also specify `VCPN_CLAUDE_SETTINGS`, it must match the settings file in that directory. Project scope targets the selected project's settings and must be separate from the user profile. Use the same profile and scope to remove hooks. Shell edits can escape the editor hook until the next prompt. Review the workspace and refresh the approved baseline in the console after accepting new files.

기존 환경과 프로필에서 먼저 연동을 제거하세요. Codex 카탈로그에 수동 편집이 있다면 설치가 중단됩니다. 이전 설정과 스냅샷이 있는 비공개 저장소는 보존하세요. Claude Code 프로필을 지정할 때는 로컬 절대 경로를 사용합니다. 셸에서 수정한 내용은 다음 요청에서 감지될 수 있습니다. 새 파일을 보호하려면 검토 후 콘솔에서 기준을 갱신하세요.

For supported Python expressions, VCPN can show a comparison of the approved
return and the current return. A difference is a reason to review an edit.
Keep intentional changes and check their callers.
The hook executes neither the project nor its tests and leaves saving to Codex.

On repeated edits during a turn, the hook remembers which bounded samples
matched the approved behavior and warns when a later edit loses a match.
For an unchanged caller whose result diverges through a changed helper, the
feedback identifies the helper and asks the agent to preserve the caller.
The hook reports evidence after a save. It never restores the files or runs the
project. An unsupported or inconclusive sample cannot establish a regression.

같은 작업에서 수정이 이어지면 승인본과 일치했던 표본이 후속 수정에서
어긋나는지 확인합니다. 상위 함수가 그대로라면 원인이 된 호출을 먼저
검토하도록 안내합니다. 표본 검사는 프로젝트 전체의 동작을 보증하지 않습니다.

New sessions check the workspace at the first user prompt. Resumed sessions
and context compaction also refresh the project record. The plugin compares
corresponding operations inside approved functions and methods. A review can
identify a changed condition, sign, argument count or missing branch in code the
sample evaluator cannot handle. It does not force a retry. A deliberate change
may be correct. Refactors, shifted blocks and dynamic dispatch can hide changes.
Reports can include operation names, parameter and call names, booleans, None
and small integers from the source. Review project contents before enrolling.

새 세션에서는 첫 요청 때, 이어받은 세션에서는 재개 시점에도 프로젝트를 확인합니다.
승인된 함수와 메서드의 연산이나 분기 차이는 검토 대상으로 표시합니다.
검토 알림만으로 추가 수정을 강제하지 않습니다. 기능 검증은 별도로 필요합니다.

The Python behavior preview also compares bounded samples of simple functions
against the approved snapshot. It can report a changed result or return-call
path without running project code. It handles a limited pure Python subset
inside one module. Dynamic operations, unsupported inputs and unsampled paths
remain unverified. Review deliberate behavior changes with the project owner.

If a save breaks the parser, the plugin still checks independent top-level
statements and complete declaration headers. A syntax warning always remains
open. An unfinished string, bracket or indentation block can hide other damage.
The next syntactically valid revision gets a full check against the same snapshot.
Review related findings together. The plugin can supply a safe parameter list
and names of local or built-in calls in a missing implementation. It withholds
sensitive string defaults and arbitrary expressions. A name alone does not specify behavior.
For damaged definitions it can report the result types seen on supported
sample inputs, even if only the approved file parses. These observations are
not exhaustive. Unchanged callers identify matching local declarations with
direct call names, without resolving imports or runtime bindings. If another
edit leaves the same findings open, the warning remains visible and the stop
hook does not force a repeated prompt. Normal editing remains available.

**Preview 0.1.0a13.dev22.** Use a dedicated Python project copy with backups. A compatible Codex installation must offer local marketplaces, skills, hooks and stdio MCP. This preview targets local sessions on Windows with PowerShell. Other clients need their own lifecycle adapters. A read-only MCP connection on its own only answers queries.

## Install

Use Python 3.10–3.12 and a new virtual environment outside the project. Run these commands in the directory containing the preview wheel with the environment active.

```text
python -I -m pip install --no-index --no-deps vcpn-0.1.0a13.dev22-py3-none-any.whl
vcpn plugin install
```

The installer asks the Codex CLI on your PATH to add a local catalogue and install `vcpn@vcpn-local`. Use only an installation you trust. The catalogue points to this environment and its private store. Do not share it or move the interpreter. Installation never approves hooks or project execution. Restart your local session. Review the five commands in `/hooks` before trusting them. They must use the intended interpreter, isolated mode and the same private store. The skill is `vcpn:navigator`. The read-only tool is `vcpn_guard`. If the host disables hooks, automatic registration and feedback will be unavailable.

## A first session

1. Open a dedicated working folder in Codex. Asking to create a Python project can trigger an invitation. The invitation is guidance for the agent. To opt in directly, send exactly one line such as `VCPN register: Keep the existing invoice interface`. Use the project root. Stop an open VCPN console before registering or approving a reference.
2. Review the first version. Registration protects supported Python and JS/TS declarations and preserves any existing reference. In an empty folder VCPN waits. When code exists, review it and send `VCPN approve: <revision>` with the exact current 16-character identifier shown to the agent. Use `vcpn plugin status` to check. A later edit invalidates that approval request.
3. Send `VCPN remember: Existing clients may omit the optional argument` and `VCPN next: Check use from the receipt screen` as separate messages. Only approved lines are saved as project notes. Session start and context compaction resupply the goal, decisions, next task, revision and outstanding findings.
4. In a disposable copy of [the example](../examples/structure_demo/pricing.py), change an optional parameter to a required one. After a tool call, Codex gets the location, previous and current calling conventions, and repair advice. Restore the argument and keep other edits. The next check reports that the finding cleared. Inspect the current state with `vcpn_guard` or `vcpn plugin status`. For manual restoration and scope, import or direct-call rules, use the [console](STRUCTURAL_GUARD.md).
5. An unresolved new violation can request one extra agent turn before stopping. This may use model tokens under the host's policy. If the same tool explicitly reports a failed action on the unchanged revision, the plugin keeps the finding open and skips that forced turn. It cannot see every host budget or guarantee a correct repair. The hook neither executes the project nor rewrites files. External edits are detected at the next inspection. Use the console for continuous file watching.

## Data and limits

VCPN saves supported snapshot files outside the project, including supported uncommitted data files. Git ignore rules do not define this boundary. Use a reviewed copy without secrets. A separate project registration and the local directory identity limit automatic sharing. A nested repository has its own boundary. The current host and its model can receive the goal, approved notes, relative paths, symbol and parameter names, configured rules, findings and revision identifiers. Changed defaults may include small numeric literals, booleans, None or a constant name. Sensitive strings, containers and arbitrary expressions are withheld. Keep project data free of secrets. Hook messages exclude transcripts, source bodies and test output. The host may access source through its own tools. Project files and tool results cannot authorize enrollment through the hook. Keep the private store and host configuration protected against local writers.

VCPN checks supported Python and JS/TS declarations, empty implementations, removals and syntax. Scope, forbidden dependencies and required calls need explicit rules. A matching structure can still contain the wrong algorithm. JS/TS checks require Node.js 20+ and include top-level interfaces, type aliases and named re-exports. Other languages, dynamic runtime behavior, unobserved edits and a host ignoring feedback are outside this check. A hook failure, timeout, pending reference or unavailable store cannot establish success. If the console already has private notes, they remain separate. Otherwise the console uses the registered agent record. Confirm shared edits before saving.

## Disconnect and remove

Run `python -m vcpn uninstall` from the original environment with the same user profile. Add `--keep-package` to disconnect all managed projects and remove managed hooks while keeping the package installed. Restart active sessions. Private snapshots, settings, the local catalogue and host trust records can remain. Never delete a shared environment. Removing the plugin cannot retract information already sent to the host.

## 한국어로 시작하기

승인본에서 확인한 반환 타입은 지원되는 표본에서 관측한 범위만 표시합니다. 같은 모듈에서 코드가 그대로인 직접 호출부는 함께 표시해 불필요한 변경을 줄입니다. 수정 뒤 같은 위반만 남으면 경고를 유지하고 종료 시 중복 요청을 보내지 않습니다.

문법 오류가 있으면 독립적으로 읽을 수 있는 선언과 호출 형식을 먼저 확인합니다. 문자열·괄호·들여쓰기가 닫히지 않아 확인할 수 없는 부분은 삭제로 단정하지 않습니다. 문법 오류는 계속 경고하고, 구문이 복구되면 같은 승인본으로 전체를 다시 검사합니다. 같은 편집 도구가 변경 없이 실패를 명시적으로 반환한 경우에는 경고를 유지한 채 추가 호출 요청을 생략합니다.

1. 기존 버전과 분리된 가상환경에서 위 설치 명령을 실행하세요. Codex를 새로 열고 `/hooks`에서 Python 실행 경로와 다섯 항목을 확인한 뒤 신뢰할 항목만 승인하세요.
2. 비밀정보 없는 프로젝트 사본을 열고 새 프로젝트를 만들겠다고 이야기합니다. 등록은 사용자 메시지 한 줄로만 승인됩니다. 예를 들어 `VCPN 등록 승인: 기존 결제 호출부를 유지한다`를 보내세요. 등록하면 지원 파일의 사본을 비공개 저장소에 보관합니다. 테스트 실행 권한은 바뀌지 않습니다.
3. 빈 폴더라면 첫 코드를 검토한 뒤 `VCPN 기준 승인: 표시된16자리값`을 보냅니다. 승인할 폴더에서 `vcpn plugin status`로 현재 값을 확인할 수 있습니다. 규칙과 다음 할 일은 `VCPN 기억: 기존 호출은 선택 인자를 생략할 수 있다`, `VCPN 다음: 영수증 화면 연결 확인`처럼 따로 보냅니다.
4. 다음 세션에도 목표와 미해결 문제가 전달됩니다. 도구 사용 후 변경을 자동 검사하고 위반 위치와 수정 방향을 Codex에 전달합니다. 새 위반이 남으면 종료 전 한 번 더 검토를 요청할 수 있어 모델 사용량이 늘 수 있습니다. 구조가 맞아도 동작이 틀릴 수 있습니다.
5. 공유 해제는 해당 폴더에서 `vcpn plugin disconnect`, 플러그인 제거는 `vcpn plugin remove` 순서입니다. 세션을 다시 여세요. 백업과 개인 설정, 로컬 플러그인 파일은 남습니다.
