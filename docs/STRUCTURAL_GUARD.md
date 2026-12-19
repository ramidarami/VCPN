# Structural Guard · Python and JS/TS preview

For a folder with no tests, this preview can compare saved edits against a snapshot you explicitly approve. It shows what changed and lets you restore one affected source file. It never marks a feature complete. Use a separate, backed-up working copy with one writer.

## Three-minute walkthrough

1. Use Python 3.10–3.12 in a fresh virtual environment. Place the release wheel in the extracted source root, install it and open a disposable copy of the example.

```sh
python -m pip install --no-index --no-deps vcpn-0.1.0a13.dev13-py3-none-any.whl
python -c "import shutil; shutil.copytree('examples/structure_demo', 'nightfall')"
python -m vcpn --project nightfall console
```

2. Keep functional tests off. Click **Protect this version** on Overview. To try explicit rules, open **Edit scope and contracts** first, enter these optional rules and use **Approve files and rules** instead.

| Field | Example | Meaning |
|---|---|---|
| Allowed edits | `pricing.py:invoice` | Only the body of this function can change. A path alone permits the whole file. |
| Forbidden imports | `http.client` | Flag this absolute import prefix, including its submodules. |
| Required or forbidden calls | `pricing.py:invoice -> nightly_rate` | Preserve the named direct call. A leading `!` on a call forbids it. |

Enter one entry per line. Paths use forward slashes. Methods use `file.py:Class.method`. A blank scope permits edits anywhere in the tracked set. Declared rules must hold when you approve the reference. You can switch deletion, signature and stub checks to review mode. Explicit constraints and syntax errors still produce violations.

3. Replace the body of `invoice` in the copy with an indented `pass` and save. After polling and debounce, inspect the warning, then click **Restore file** and confirm. Structural Guard restores that entire file, checks the bytes and compares the structure again. It keeps other files. The functional test count stays empty.
4. Edit a calculation without changing a declaration or required call. The reference stays fixed even if the structure is intact. Only a test or a review can establish whether the calculation is correct.
5. Close the service with **Stop**. Closing the tab alone leaves the watcher active.

## Boundaries

- The static comparison includes annotated Python class attributes and top-level TypeScript interfaces, type aliases and explicit named re-exports. JS/TS requires Node.js 20+ on PATH. No type resolution, runtime checks or UI validation are performed. A formula inside an unchanged JS function can change without a warning.

- Syntax errors stay blocking. A partial scan can flag a missing declaration, changed parameters, an empty implementation or a rule violation in readable statements. It skips uncertain deletions, unreadable bodies and whole-file scope comparisons until the file parses. Always review the next full scan.

- Python files outside test folders, under the existing snapshot limits and exclusions. Public and private definitions directly inside modules and classes are tracked. The checker analyzes syntax without importing a project or executing its code. Function-scope checks compare the surrounding AST and ignore formatting. A declaration change can be intentional and compatible.
- Direct calls and absolute imports are checked by spelling. Dynamic dispatch, rebinding, runtime behavior, nested functions, definitions under control flow, UI outcomes and algorithmic correctness are outside this guarantee. The presence of a call does not prove that it runs.
- An approved reference is independent of a test pass. A structural alert holds automatic tests and passing-snapshot updates. Manually requested tests still need their normal execution permissions. Untrusted code requires isolation. Resolving a warning does not run tests. The watcher's restore action for passing tests is separate.
- Restore replaces the selected file, including other edits in that same file. The latest pre-restore bytes are kept in the private database. No automatic structural rollback. New files are never deleted. A missing file can be restored if its parent remains and there is no possible rename. Test/config changes, stale checks, unsafe paths and concurrent edits can block restore. Stop other writers before confirming. Local checks cannot eliminate every filesystem race.
- The console keeps copies of tracked files on this PC. Keep secrets out of the project. Without a custom `VCPN_HOME`, this preview has a separate profile named `.vcpn-user-a13-dev13`. Removing the reference does not erase retained backups. Keep the private console URL to yourself.

## 한국어 사용법

Python 클래스의 타입 주석 필드와 TypeScript의 최상위 인터페이스·타입 별칭, 명시적으로 이름을 지정한 재내보내기를 비교합니다. JS·TS 검사에는 Node.js 20 이상이 필요합니다. 타입 해석과 실행 결과는 별도로 확인하세요.

테스트가 없는 Python 프로젝트의 사본을 엽니다. 현황판에서 **현재 구조 보호하기**를 눌러 기준 파일 보관을 승인합니다. 기능 테스트 허용이나 AI 연결은 필요 없습니다. 별도 범위가 필요하면 먼저 **변경 범위 및 계약 설정**을 열고 위 표처럼 입력한 후 **현재 파일과 규칙 승인**을 누르세요.

예제 사본에서 `pricing.py`의 `invoice` 함수 본문을 들여쓰기한 `pass`로 바꾸고 저장합니다. 경고에서 **이 파일 복구**를 누르고 확인합니다. 선택한 파일 전체가 승인 시점으로 돌아갑니다. 같은 파일의 다른 변경도 되돌아가므로 편집을 멈추고 확인하세요. 다른 파일은 유지됩니다.

**검사한 구조 유지 · 동작 미확인**는 동작 검증을 의미하지 않습니다. 계산식 변경이나 동적 호출은 놓칠 수 있습니다. 기준 갱신은 검토 후 직접 승인하세요. 구조 위반 발생 시 자동 기능 검사와 정상 기준 갱신이 보류됩니다. 경고 후 추가 편집, 검사 파일 변경, 폴더 삭제, 이름 변경 가능성이 있으면 복구가 차단될 수 있습니다. 마지막 복구 직전 내용은 비공개 저장소에 남습니다. 반드시 별도 백업을 유지하세요. 사용 후 **종료**로 감시를 끝내세요.
