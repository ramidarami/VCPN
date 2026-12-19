# Operating boundaries

[Console guide](CONSOLE.md) · [한국어 안내](CONSOLE_KO.md)

VCPN is a local Python harness. Use a reviewed checkout, a trusted plan and a separate working copy. Back up the source and capsule together before a handoff or recovery.

## Console and editor integrations

- User registrations run a pinned local interpreter. They expose check counts for an enrolled working directory. No test permission is granted by detecting a host. Keep the private registration store and its full configuration backups out of source control.
- Each wizard route checks the loopback listener on Windows and Linux. On other platforms confirmation is session-based. Metadata can be misleading. Confirm ownership independently. If an engine needs authentication its separate bearer key is used only for that origin in the current session. Never put cloud credentials in this dialog.

- **Local trust.** `vcpn setup` starts the wizard. Approving local execution through the console or `--trust-local` permits tests and later edits to run under your account. Approval persists for this project and Python environment. An automatic check can execute a change before you review it. Keep this off for untrusted code. A copied workspace does not isolate your files, network or account.
- **Restoration.** The watcher checks changes after a save. Review failures before restoring. Automatic rollback can overwrite edits within snapshot scope. Enable it only on a dedicated copy with backups and no competing writers. A passing snapshot covers only the checks that ran.
- **Private controls.** Protect the console URL, project key and private store, including snapshots and settings backups. Anyone able to use the console can change settings and trigger actions. Close the service with `vcpn stop`. Closing the window may leave it running.
- **Routing.** A discovered port does not establish who runs it. Approve only an engine you control that keeps data local. The proxy receives the whole request. Enabling context can also share objectives, decisions, task paths and failure information with that engine. Inspect notes before enabling it. Never use a provider secret as the proxy key.
- **Removal.** `vcpn disconnect` revokes local approvals and removes managed registrations for this project. Use `vcpn uninstall` for all registered projects and package removal. Restore manual settings separately. Keep the same account and private store until cleanup finishes. The package leaves project data and snapshots in place.

## Capsules and planned changes

- **Code execution.** The quickstart runs shipped test fixtures under your account. Review the example first. The CLI flags `--allow-exec` and `--allow-local-exec` run project code with host privileges. Consent can persist. Use local execution only for trusted, reviewed fixtures. Use the [disposable verifier](ISOLATION.md) for generated code. An AST check, a temporary directory and a virtual environment provide no OS isolation.
- **Private data.** Keep credentials and sensitive files out of the project. Selected files, goals, previous code and diagnostics can enter prompts. The capsule, optional audit logs, event history, status output and verification sessions can contain private information. A loopback server may forward requests. Verify ownership and settings before sending anything.
- **Integrity.** The source snapshot covers Python and supported data files, with exclusions for hidden files, environments and build outputs. See [the snapshot implementation](../vcpn/core.py). Default bounds are 4,096 files, 64 MiB combined and 8 MiB per file, configurable at initialization. A snapshot outside the bounds is refused. Unsupported files are outside the revision. Keep relevant assets within scope.
- **Acceptance.** VCPN checks earlier completed steps and the current step. It also runs discovery at the final step. The navigator requires matching coverage receipts on promotion. Test identity and source hashes help detect inconsistent state. They do not authenticate a hostile writer or guarantee the quality of the tests. Keep independent checks outside model-visible input and run them on a separate grading copy.
- **Recovery.** An interrupted promotion leaves a pending record. Keep the original project boundary intact. Never delete the database to bypass a failed recheck. An older capsule may require a fresh project copy. There is no automatic schema migration.
- **External drafts.** Keep the exported file private. It contains source code. A ticket binds a draft to a project, revision and task and detects stale edits. It is not a signature. Review the diff before supplying the candidate hash. Preview reads and compiles syntax without executing the draft. Only the experimental Hyper-V route can apply an external draft. Keep other writers out of the project during verification.
- **Local board.** Anyone who obtains the private loopback URL on this machine may see goals, step labels and counters until the server stops. Browser history and clipboard contents may persist. The board never starts work. It hides outdated progress on a changed snapshot.
- **MCP.** Configure the [progress companion](MCP.md) only on a trusted host. It reads project files locally to compare the snapshot. Keep `--share-task` disabled unless the host can receive goals, target paths, check names and decisions. Access to a machine, its filesystem and its process settings is outside the protocol's protection.

When reporting a problem, share a minimal synthetic example, Python version and sanitized event types. Never attach a capsule, credentials, model traces or original private sources.
