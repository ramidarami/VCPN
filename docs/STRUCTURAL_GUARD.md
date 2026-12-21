# Structural Guard · Python and JS/TS preview

For a folder with no tests, VCPN compares saved edits against a snapshot you explicitly approve. It can restore an eligible Python or JS/TS function or an affected source file. Compatible additions to a TypeScript options type and optional trailing arguments preserve the previous contract. Existing bindings, defaults, and required fields remain protected. Use a separate, backed-up working copy with one writer.

## Three-minute walkthrough

1. Use Python 3.10–3.12 in a fresh virtual environment. Place the release wheel in the extracted source root, install it and open a disposable copy of the example.

```sh
python -m pip install --no-index --no-deps vcpn-0.1.0a13.dev22-py3-none-any.whl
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

3. Replace the body of `invoice` in the copy with an indented `pass` and save. Inspect the warning, then click **Restore only invoice** and confirm. Structural Guard restores that function and compares structure again. Edits elsewhere in the file stay in place. The functional test count stays empty.
4. Edit a calculation without changing a declaration or required call. The reference stays fixed even if the structure is intact. Only a test or a review can establish whether the calculation is correct.
5. Close the service with **Stop**. Closing the tab alone leaves the watcher active.

## Review two files

Use a new, empty folder with the installed virtual environment active and Node.js 20+ on PATH. No agent, test suite or model is needed. Save these two files.

`size.ts`

```ts
export const resize = (w: number, ratio = 4) => w * ratio;
```

`page.mjs`

```js
import { resize } from './size.ts';
export function paint(w, {ratio}) { return resize(w, ratio); }
```

After reviewing both files, send a registration event to the installed plugin. This command enrolls the current folder and saves a private snapshot. In a connected agent, simply send the registration text instead.

```sh
python -I -c "import json, os; print(json.dumps(dict(cwd=os.getcwd(), session_id='walkthrough', hook_event_name='UserPromptSubmit', prompt='VCPN register: Keep the public drawing interface')))" | python -I -m vcpn.plugin hook
vcpn plugin status
```

Now change the first file to `export const resize = (w: number) => w;` and the second function to `export function paint(w, {ratio, fast = false}) { return resize(w, 2); }`. Run `vcpn plugin status`.

Look for a signature finding on `size.ts` and an `argument_review` on `page.mjs`. Restore the original declaration and pass `ratio` through again. Keep `fast = false`. Check status again. The compatible option should remain and the two findings should clear. Run `vcpn disconnect` to end the exercise. Local backups remain.

빈 연습 폴더에 위 파일 두 개를 저장하고 등록합니다. 선언과 호출을 바꾼 뒤 `vcpn plugin status`에서 두 파일의 진단을 확인하세요. 새 선택 옵션은 남겨 두고 기존 매개변수와 전달만 복구하면 두 진단이 해제됩니다. 실습 중 프로젝트 코드는 실행하지 않습니다.

## Boundaries

- If a required call disappears or a forbidden call is added, the console can offer the eligible function containing that call. Review the entire function before restoring. The guard checks for remaining call violations in that function and new structural findings before writing. Other functions may still have open findings.
- A direct parameter passed to an imported or module-level function can be compared to a new literal. Property access, local aliases, method calls, repeated calls and existing literal arguments may prevent a match. A compatible extension to a named TypeScript interface can still trigger a signature warning.

- For JS/TS, the guard compares direct calls to module functions and imported identifiers. It can flag missing forwarded parameters when the same function still accepts them. It skips ambiguous matches, spreads and complex expressions. A shorter call may be intentional.

- Agent diagnostics can also highlight a forwarded parameter replaced with a masked literal, or a change between strict and inclusive comparisons of the same pair of simple names or properties. These suggestions are advisory. They do not stop automatic tests or create console restore targets. Hooks can show up to six other changed, approved source paths alongside findings. This is a partial guide to files, never permission to edit them.

- The static comparison includes annotated Python class attributes and top-level TypeScript interfaces, type aliases and explicit named re-exports. JS/TS requires Node.js 20+ on PATH. No type resolution, runtime checks or UI validation are performed. A formula inside an unchanged JS function can change without a warning.

- Syntax errors stay blocking. A partial scan can flag a missing declaration, changed parameters, an empty implementation or a rule violation in readable statements. It skips uncertain deletions, unreadable bodies and whole-file scope comparisons until the file parses. Always review the next full scan.

- Python files outside test folders, under the existing snapshot limits and exclusions. Public and private definitions directly inside modules and classes are tracked. The checker analyzes syntax without importing a project or executing its code. Function-scope checks compare the surrounding AST and ignore formatting. A declaration change can be intentional and compatible.
- Direct calls and absolute imports are checked by spelling. Dynamic dispatch, rebinding, runtime behavior, nested functions, definitions under control flow, UI outcomes and algorithmic correctness are outside this guarantee. The presence of a call does not prove that it runs.
- An approved reference is independent of a test pass. A structural alert holds automatic tests and passing-snapshot updates. Manually requested tests still need their normal execution permissions. Untrusted code requires isolation. Resolving a warning does not run tests. The watcher's restore action for passing tests is separate.
- Function restore is available for a flagged and unambiguous callable in a valid file. It covers Python functions and methods, including decorators, and JS/TS functions and methods with precise source locations. It replaces edits inside the selected callable. Missing or ambiguous functions and invalid files use separately confirmed file restore when eligible. File restore replaces every edit in the selected file. The latest pre-restore bytes are kept in the private database. New files are never deleted. A missing file can be restored if its parent remains and there is no possible rename. Test/config changes, stale checks, unsafe paths and concurrent edits can block restore. Stop other writers before confirming.
- The console keeps copies of tracked files on this PC. Keep secrets out of the project. Without a custom `VCPN_HOME`, this preview shares the default profile `.vcpn-user-a13-dev13` with other builds in this series. Removing the reference does not erase retained backups. Keep the private console URL to yourself.

## 한국어 사용법

Python 클래스의 타입 주석 필드와 TypeScript의 최상위 인터페이스·타입 별칭, 명시적으로 이름을 지정한 재내보내기를 비교합니다. JS·TS 검사에는 Node.js 20 이상이 필요합니다. 타입 해석과 실행 결과는 별도로 확인하세요.

테스트가 없는 Python 프로젝트의 사본을 엽니다. 현황판에서 **현재 구조 보호하기**를 눌러 기준 파일 보관을 승인합니다. 기능 테스트 허용이나 AI 연결은 필요 없습니다. 별도 범위가 필요하면 먼저 **변경 범위 및 계약 설정**을 열고 위 표처럼 입력한 후 **현재 파일과 규칙 승인**을 누르세요.

예제 사본에서 `pricing.py`의 `invoice` 함수 본문을 들여쓰기한 `pass`로 바꾸고 저장합니다. 경고에서 **이 함수만 복구 invoice**를 누르고 확인합니다. 대상 함수 안의 편집은 승인본으로 교체되고 같은 파일의 다른 변경은 보존됩니다. **이 파일 복구**를 고르면 선택한 파일 전체의 편집이 교체됩니다.

**검사한 구조 유지 · 동작 미확인**는 동작 검증을 의미하지 않습니다. 계산식 변경이나 동적 호출은 놓칠 수 있습니다. 기준 갱신은 검토 후 직접 승인하세요. 구조 위반 발생 시 자동 기능 검사와 정상 기준 갱신이 보류됩니다. 경고 후 추가 편집, 검사 파일 변경, 폴더 삭제, 이름 변경 가능성이 있으면 복구가 차단될 수 있습니다. 마지막 복구 직전 내용은 비공개 저장소에 남습니다. 반드시 별도 백업을 유지하세요. 사용 후 **종료**로 감시를 끝내세요.
