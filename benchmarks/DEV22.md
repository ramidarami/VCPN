# VCPN 0.1.0a13.dev22 release evaluation

## Operational checks

- Windows x64 setup installs for the current user, runs the offline demo, and offers optional Codex and Claude Code connections. Removing a managed connection preserves unrelated user settings.
- The approved structural index is reused while the approved revision, policy, analyzer versions and runtime are unchanged. Checks still use current project files. The first check can rebuild an old or invalid index.
- The frozen eligibility matrix retained all 52 required violations and all 12 expected review notices. All 20 compatible changes were accepted, versus 15 on the earlier baseline. The 16 observation-only cases were recorded separately. This matrix measures contract detection with prepared source edits.
- Symbol restore covers unambiguous supported Python functions and class methods, including decorators, and supported JS/TS callables with source ranges. Restore requires the same checked revision and preserves edits outside the selected symbol. The parser must provide a supported and unambiguous location.
- `contract-export` emits standard-library Python assertions without executing project code. Developers review the cases and run them in their existing CI environment. VCPN's paired isolated verification remains a Windows Hyper-V workflow.

[Structural guard](../docs/STRUCTURAL_GUARD.md) · [Rejection contracts](../docs/REJECTION_CONTRACT.md) · [Windows setup](../docs/WINDOWS_SETUP.md)

## Native Claude Code pilot

We reused two frozen JS/TS repair projects, with identical starting damage and prompts in both arms. Claude Code 2.1.319 used Qwen4-35B-A3B Q4 via Basalt on an RTX 4070 with 32K context. Each arm started a new model server and had the same cap of two saves and eight model requests. All 37 functional checks ran independently in a verified Hyper-V guest. The two cases were reused to evaluate this release. Each arm ran once per case.

| Result | Original | + VCPN |
| --- | ---: | ---: |
| Caption timing | 16/18 | 16/18 |
| Room reservations | 13/19 | 18/19 |
| Total independent checks passed | 29/37 | 34/37 |
| Recovered | 6/14 | 11/14 |
| Previously passing checks lost | 0/23 | 0/23 |
| Intended behavior preserved | 5/5 | 5/5 |
| Model requests | 8 | 8 |
| Saved edits | 2 | 4 |
| Input + output tokens, including cache reads | 19,814 | 24,585 |
| Preparation, agent work and final verification | 77.37 s | 85.97 s |
| Model load, reported separately | 25.1 s | 25.0 s |

The five additional passes came from the reservations project, where Original made no saves and VCPN made two. This comparison shows a quality improvement at a higher token and time cost. It provides no estimate of average effect across projects. Timing excludes model load and grading of intermediate saves.

## Portable contract test

The Windows CLI exported the documented example without running project code. The exact exported unittest then passed in an Alpine Linux guest with a reviewed adapter fixture. macOS execution was not measured.

## Hook latency

Windows, Python 3.12.10 and Node.js v26.13.0, five paired runs per condition. Times are median hook process start-to-response latencies for mixed Python and TypeScript trees. The comparator reparses the approved snapshot before the guard runs.

| Files | Unchanged | One Python edit | One TypeScript edit |
| ---: | ---: | ---: | ---: |
| 50 | 872 → 645 ms | 888 → 686 ms | 1,089 → 929 ms |
| 100 | 1,081 → 818 ms | 1,126 → 852 ms | 1,340 → 1,066 ms |
| 200 | 1,514 → 1,132 ms | 1,556 → 1,161 ms | 1,769 → 1,348 ms |

Median hook latency fell by 14.7%–26.0% across the nine conditions. All 45 paired hook responses and all nine direct diagnosis results matched. The approved index required no structural reparsing on unchanged checks. A single-file change parsed one current file. First-time indexing was measured separately. These figures exclude elapsed time inside the editor and the model.

## Native Codex pilot

One frozen Python repair project, one run per arm, with the same shared damage, Basalt Qwen4-35B-A3B Q4 on RTX 4070, 32K context, and a cap of two saves and seven model requests. The comparison arm received the Git diff in its first request. Each arm started a separate model process. The 14 functional checks ran independently inside Hyper-V.

| Result | Codex + Git diff | Codex + VCPN |
| --- | ---: | ---: |
| Functional checks passed | 14 | 14 |
| Recovered checks | 3 | 3 |
| Previously passing checks lost | 0 | 0 |
| Intent checks preserved | 3 | 3 |
| Model requests | 4 | 5 |
| Saved edits | 1 | 1 |
| Input + output tokens | 26,126 | 33,542 |
| Preparation, agent work and final verification | 19.75 s | 27.25 s |
| Model load, reported separately | 12.30 s | 13.70 s |

This is a single paired run. It does not establish a general latency, token or accuracy advantage.
