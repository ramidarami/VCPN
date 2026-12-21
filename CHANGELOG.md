# Changes

## 0.1.0a13.dev22 · Windows installation and contract guard

- Reuse the approved structural index across hook processes.
- Preserve compatible TS optional extensions and Python optional keyword additions.
- Extend verified selective restoration and offer read-only advice for straightforward argument substitutions.
- Export rejection contracts as portable unittest source for existing CI.

## 0.1.0a13.dev20 · Windows setup

- Added an offline Windows x64 installer that runs the Shipping demo after installation and offers separate opt-in connections for Codex and Claude Code.
- The installer bundles the PSF Python runtime for the current Windows user. Uninstall restores managed agent settings and preserves project data.

## 0.1.0a13.dev19 · Rejection contracts

- Optional `vcpn contract-check` compares an approved Python project with a candidate in a verified Hyper-V guest. It uses developer-supplied rejection cases and reports lost development checks for the measured revisions.

## 0.1.0a13.dev18 · Installation and recovery

- Codex can install in a new Python environment after you remove the previous integration. An unchanged, unregistered catalogue stays in place. The installer refuses conflicting registrations and modified catalogues.
- Claude Code user hooks follow the selected local profile. Project hooks use the chosen project. Conflicting profile settings stop installation before any write.
- A missing required call or an unexpected forbidden call now identifies the eligible Python function for selective restore. The console keeps nearby edits and rechecks the affected function before saving.

## 0.1.0a13.dev17 · Review both sides of an edit

- Agent feedback now identifies certain JS/TS parameter-to-literal substitutions and changes to inclusive or exclusive comparisons. These are review notes. They do not trigger a restore, block local tests, or force a repair turn by themselves.
- Initial feedback can name up to six additional changed, approved source paths so agents with limited file discovery can find related work.

## 0.1.0a13.dev17 · Follow-up checks

- After an edit clears some findings, the hook keeps reporting unchanged outstanding findings without requesting another turn solely for them.

## 0.1.0a13.dev16 · JavaScript and TypeScript argument forwarding

- The guard reports a missing forwarded parameter at its call site. Hook feedback includes the current and approved calls together and keeps private default values masked.

## 0.1.0a13.dev15 · JavaScript and TypeScript options

- The structural guard accepts a compatible addition to a destructured options parameter when existing bindings, defaults and type requirements are preserved. If another part of the same declaration breaks, feedback identifies the optional keys to retain during repair.

## 0.1.0a13.dev14 · Narrow recovery and unified cleanup

- The console can restore an eligible top-level Python function from the approved reference while preserving edits elsewhere in the file. The recovery checks the revision again and keeps the preceding file locally.
- `vcpn uninstall --keep-package` uses the managed uninstall cleanup to remove hooks and disconnect projects without removing the wheel. It keeps unrelated host settings and local snapshots.

## 0.1.0a13.dev13 · Registration, handoff and packaging fixes

- Project disconnect now revokes agent enrollment. Managed uninstall removes the native installations recorded under the current private store. Claude Code settings are restored byte for byte if untouched, and later unrelated edits are retained.
- The console, enrolled agents, task-enabled MCP and the local relay read the same approved notes. Existing private console notes stay separate. The automatic context filter handles Korean word endings and explicit topic exclusions.
- Structural reports distinguish unchanged declarations from verified behavior. Python annotated class fields, TypeScript interfaces and type aliases, and named JS/TS re-exports are compared.
- Source, distribution metadata and the installation guides now refer to one release revision.

## 0.1.0a13.dev12 · Hook and structural diagnostics fixes

- Claude Code launches hooks with executable and argument fields. Install and removal preserve user handlers inside the same matcher group.
- JS/TS checks use the bundled Babel parser with Node.js. They report syntax errors and compare arrow signatures, exports and generic constraints. Quoted and sensitive defaults stay out of feedback.
- This candidate uses a separate local user store. Python and the offline demo do not require Node.js.

## 0.1.0a13.dev11 · Multi-host adapters & JS/TS structural guard

- **Multi-host plugin CLI:** Added `--host claude-code` (4 hooks with atomic `settings.json` merge/remove preserving existing user hooks and settings, plus `Stop` hook support without `turn_id`) and `--host mcp` bundle export alongside the existing `--host codex` 5-hook adapter.
- **Zero-dependency JS/TS structural analyzer (`vcpn/js_structural.py`):** Added state-machine lexical and structural contract verification for `.js`, `.mjs`, `.cjs`, `.jsx`, `.ts`, `.mts`, `.cts`, and `.tsx` files (syntax errors, functions/arrows/class methods, signatures, stub regressions, removed declarations, forbidden imports, required/forbidden calls, `approved_parameters` feedback, and auto-relevance symbol indexing).
- **Carries forward `dev9` precision & auto-relevance fixes:** Safe default value visibility, call-site expression diffs, approved-vs-current behavior comparison without reverting intentional edits, and deterministic local-proxy auto-relevance gating (project prompts injected; unrelated prompts pass through byte-identically).

## 0.1.0a11 · Guided setup

- Windows launcher with offline installation, folder selection, a fresh shipping example and uninstall.
- One project setup flow for goals, optional tools and checks. The overview recommends the next step.
- Send a question through an approved local model connection without copying a URL or key. Context sharing starts off.
- Show workspace-specific app activity and folder overrides. Restored snapshots and fresh checks have distinct states.

## 0.1.0a10 · Choose your connections

- Review available local APIs, offline profiles and conflicts together. Activate multiple authenticated proxies with separate keys.
- Register a read-only progress tool in selected user profiles. Keep project goals and permission to execute tests separate.
- Restore managed user settings through the console, `vcpn disconnect --all` or `vcpn uninstall`. Keep the environment for this alpha separate from older installations.

## 0.1.0a9 · Editor connections and local console

[Console guide](docs/CONSOLE.md) · [한국어 안내](docs/CONSOLE_KO.md)

- Open `vcpn setup` in a working copy to discover tests, local engines and supported MCP hosts. Approve integrations individually. Reopen the controls with `vcpn console`. The read-only `board` remains available.
- Watch stable file changes and compare test results with a passing snapshot. Local unittest and pytest runs require project trust. The Hyper-V watcher uses unittest. Automatic rollback requires separate approval.
- Route compatible local chat clients through an authenticated loopback proxy. Optional project context goes before the latest user message. The console reports request counts and available token usage.
- Back up supported project settings before adding MCP entries. Use `vcpn disconnect` for managed links or `vcpn uninstall` for cleanup and package removal. Manual client settings and project data remain.
- Historical model measurements retain their original build labels. This release makes no new model performance claims.

## 0.1.0a8 · Existing project workflow

- Run `vcpn demo` directly from a wheel. The example checks its packaged inputs before running its scripted sessions.
- Preview direct links between Python functions and unittest methods with `start`. Confirm the selected scope and source revision before creating a capsule.
- Resume a task with `next`, export an isolated draft file outside the project and preview its exact diff with `review`. Experimental application requires the reviewed hash, Hyper-V and matching cumulative check receipts.
- Follow verified progress on a local English or Korean board. The installed stdio server shares counts by default and offers task handoff through an opt-in read-only tool.
- The repair policy is unchanged. Offline tests use fixed edits. Neither new model performance nor live Hyper-V verification of the external draft path is claimed.

## 0.1.0a7 · Public alpha candidate

- Carries forward the Python navigation engine from 0.1.0a6.dev22. Its opt-in navigation policy tracks helper calls, conditional writes, return components and earlier rejected drafts against their source revisions.
- Checks the committed coverage record before switching identities or reporting an already-completed plan. A missing or altered current record blocks resumption when the receipt requires it.
- Requires local execution consent for the scripted CLI path, since the chosen project supplies the tests.
- Adds a three-step offline walkthrough and an optional progress-only MCP companion in the source distribution.
- Includes the complete release test suite in the source distribution. The wheel carries the CLI and library.

The published evidence describes earlier builds. No new model-performance claim is made for this release.
