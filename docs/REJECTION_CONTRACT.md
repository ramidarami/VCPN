# Rejection contracts for Python projects

## Export tests for an existing CI runner

`vcpn contract-export --example` prints an editable example manifest. `vcpn contract-export --spec rejection-contract.json` prints a standard-library `unittest` file without importing or running the project. These commands run with Python on Windows, macOS or Linux. Save the generated source in the test directory as `test_vcpn_rejection_contract.py` and run it using the isolation and permissions already configured for your project's CI. The exported test is a portable assertion file. VCPN's paired comparison receipt still requires its verified Hyper-V guest.

```sh
vcpn contract-export --example > rejection-contract.json
# Edit the manifest for your adapter and the cases you want to protect.
vcpn contract-export --spec rejection-contract.json > tests/test_vcpn_rejection_contract.py
```

On Windows PowerShell, use `| Set-Content -Encoding utf8 FILE` to save the output as UTF-8. Keep the portable tests separate from a paired `contract-check` run, which reserves its generated test filename.

## Compare isolated revisions

Run the optional contract check when an operation should reject bad input without changing state. A developer supplies one or more starting states, valid prefixes and inputs to reject. VCPN combines the examples and runs both project revisions in a verified disposable Hyper-V guest. It also compares the projects' existing unittest checks. Exit code 0 means the contract probes passed and all previously passing checks were preserved.

## Register a contract

Place the same public functions in both project copies. The factory returns a state. The operation takes **state, steps** and returns **new state, status**. For example, an editor adapter can expose `make_document(width)` and `apply_edits(document, steps)` from `editor.py`. The prefixes should succeed in the state returned by the factory. Use JSON values in the manifest.

```json
{
  "module": "editor",
  "factory": "make_document",
  "operation": "apply_edits",
  "contexts": [
    {"id": "empty", "args": [4], "prefix": []},
    {"id": "after_write", "args": [4], "prefix": [{"kind": "set", "index": 0, "text": "new"}]}
  ],
  "rejections": [
    {"id": "bad_index", "entry": {"kind": "clear", "index": -1}, "status": "invalid"},
    {"id": "unknown_edit", "entry": {"kind": "unknown", "index": 1}, "status": "invalid"}
  ]
}
```

This produces four checks. Each compares the returned status and state, the original state and the input steps. The JSON file is limited to 32 KiB, and VCPN runs at most 12 combinations per revision. The adapter passes only test values and should produce snapshots that support equality comparison.

## Check a candidate

Prepare the verified guest and keep its broker active. Use two separate, non-nested directories, with the same development tests in both. The command treats the named reference as the approved starting point and prints a receipt containing the exact revision digests. Store the JSON separately if you need a record. [Prepare Hyper-V](ISOLATION.md#prepare-a-verifier)

```powershell
vcpn --project candidate contract-check --reference approved --spec rejection-contract.json --hyperv-session session --hyperv-media media
```

| Exit | Meaning |
| --- | --- |
| 0 | All contract probes passed and previously passing checks stayed passing. |
| 1 | A contract probe failed or a prior pass was lost. Review the JSON and retain the approved copy. |
| 2 | The input or isolated verification receipt could not be validated. |

The check leaves both directories as they were. VCPN rejects a source change during checking or a change to the registered tests between the two copies. The receipt lists unresolved development checks separately. Ordinary tests that already failed can remain unresolved when the gate passes. No model participates in this command. The limit is the contract and cases the developer supplied.

## 한국어 빠른 안내

이미 승인한 Python 프로젝트와 수정한 사본을 각각 준비하세요. 둘의 테스트 폴더는 동일해야 합니다. JSON에 상태 생성 함수, 호출 함수, 정상 선행 작업과 거절해야 할 입력을 등록합니다. 위 명령을 실행하면 Hyper-V에서 두 사본을 검사하고, 실패 시 상태나 입력이 달라졌는지와 이전 통과가 사라졌는지를 알려줍니다. 두 사본의 파일은 자동 변경하지 않습니다.
