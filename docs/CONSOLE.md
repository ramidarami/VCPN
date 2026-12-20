# Use VCPN with your editor

[한국어](CONSOLE_KO.md) · [Install the wheel](USER_GUIDE_EN.md) · [Security](SECURITY.md)

## Open one project

### First run

Install the release wheel in a dedicated environment and run `vcpn setup` from the project root with that environment active. For the shipping walkthrough, copy `examples/regression_demo` from the matching source ZIP to a new folder and open that copy. Run `vcpn demo` to try it directly in the terminal.

1. **Project** shows the selected folder, detected test files and a place to record goals. Opening a folder alone grants no permission to run tests.
2. **Tools** lets you connect a local service or a coding app. Review changes before approving. Bulk selection skips unavailable items, protected endpoints, profile-only matches and conflicts. You can continue without connecting.
3. **Checks** offers test execution for trusted projects. Watch only leaves execution off. Enable automatic checks if desired.
4. **Overview** suggests the next step. In the fresh example, verify two checks first. In the example copy only, change `else 5` to `else 0` in `shop.py` and save. Run a check if automatic checks are off. Confirm one lost pass, restore passing files and recheck for 2/2.

### Use a connected tool

- **Ask AI** lists local models from your approved service. No relay key or URL is needed here. A protected engine may require its own session credential. Only Send initiates generation. Each question is independent. Context sharing is optional and applies across connected engines. Answers never edit files.
- For a coding app, reopen the same folder and paste the request from **Overview**. User registrations share check counts. Folder-specific connections take precedence. The console separates registration from calls in this workspace.
- For a different chat client, use advanced connections under Tools. Manual endpoint changes in that app must be reversed there.
Run `python -m vcpn uninstall` in the original environment and user profile to clean up native registrations and remove the package. On Windows this command waits for the result.
Add `--keep-package` to clean up all managed project connections and host settings while leaving the package installed.

The wizard supports user settings for Codex, Claude Code, Cursor and OpenCode V2. A profile alone does not prove an app is installed. Existing Codex TOML needs Python 3.11+ or tomli. API discovery checks loopback ports 11434, 11466, 11467, 8080 and 1234, local OLLAMA_HOST, saved origins and supported Strata launch profiles. Protected engines require a separate session key. After a restart, confirm the endpoint again. Approving a new local engine can turn on automatic context and saved diagnostics. Check the sharing controls before sending a prompt.

The default private store is `~/.vcpn-user-a13-dev13`, shared by builds in this series. To evaluate builds separately, use a dedicated absolute `VCPN_HOME` and a separate agent profile. Keep that location consistent for the console, MCP host and cleanup. The store contains configuration backups. A project disconnect leaves your user links available elsewhere. The all-projects command also removes those links.

Run `vcpn setup` in the project root, or run `vcpn --project PATH setup` from elsewhere. Choose a local working copy without secrets. The wizard looks for tests, supported agents and local engines. Test execution and automatic rollback start disabled. No engine receives context before your approval.

The console opens in a separate browser window where supported, or in your browser. Keep its private control URL to yourself. Use `--no-open` to print the URL only.

| To… | Command in the project root |
|---|---|
| Start setup and return to your terminal | `vcpn setup --background` |
| Reopen the controls | `vcpn console` |
| Stop this project's watcher, proxy and console | `vcpn stop` |
| View an existing capsule without controls | `vcpn board` |

Closing the window alone can leave the service running. In foreground mode, Ctrl+C in the original terminal also stops it. Apply changes in the open console or stop it before running setup with new options.

## Protect a working change

1. Choose your test runner. Test discovery reads source files. It cannot prove that a test runs.
2. **Trust local execution only if you trust this project and future edits.** A local run copies tracked files and starts Python with your account's permissions. Tests can access your files and network. Keep this mode off for unreviewed agent output. Use [Hyper-V](ISOLATION.md) for untrusted code. The watcher supports `unittest` in a prepared guest with `VCPN_HYPERV_SESSION` and `VCPN_HYPERV_MEDIA` set.
3. Run checks before editing. A complete pass with at least one check establishes a restore point. Automatic checking waits for writes to settle. An unavailable runner, missing checks or a changed test contract requires inspection.
4. When a previously passing check disappears or fails, pause your editor and inspect the revision. Confirm rollback only if you want to replace the affected files with the last passing copy. VCPN saves the pre-rollback state and suppresses its own write events. Further edits, added or deleted files and changed checks can block restoration. Keep a separate backup.

For a trusted project you can also approve automatic local checks from the terminal. Pick one runner. The approval persists for this workspace and Python environment. Install pytest in the same environment first if needed. The watcher disables third-party pytest plugin autoload.

```sh
vcpn setup --framework unittest --trust-local --automatic
```

Use `--framework pytest` for pytest. Start in warning mode. Optional automatic rollback requires separate approval and a passing baseline in the active session. The watcher checks files **after** an external editor saves. Its results do not mark capsule steps complete. Direct edits can make an existing capsule stale.

## Route local chats

1. Confirm that you control the engine and it keeps requests local. A detected port only indicates a response. Choose its bare address, for example `http://127.0.0.1:11434`. Approve the engine again after restarting the service.
2. In a client that supports a custom base URL and credentials, save the previous settings. Use the console's **proxy address** and project key. For an OpenAI-compatible provider use the proxy address with `/v1`. For native Ollama use the bare proxy address. Send the project key as a Bearer token or `X-API-Key`. The proxy consumes this key locally. For a protected engine use the detected session credential flow if available.
3. Send a normal message. Check the request counter. A model list lookup alone does not count. Built-in chats that call their own engine directly can bypass the proxy. Use the file watcher or MCP there.

Supported generation routes are `/v1/chat/completions`, `/v1/responses`, `/api/chat` and `/api/generate`. The engine must handle the chosen route. A browser app needs a local backend that sends requests on its behalf. Cross-origin browser requests are blocked.

New workspace connections default to **Automatic** after local engine approval. It uses the latest user text, project file names and Python or JS/TS symbols to decide when to share. Requests classified as unrelated pass through unchanged. This filter can be wrong. Use **Always share** or **Never share** to override. Existing settings retain their former on or off choice. With injection enabled, **minimal** adds the goal and available constraints, **standard** adds decisions and the current task, and **strict** adds available failure information. The relay inserts a user-role note before the last user message and leaves the earlier prefix intact. Disable injection if the template rejects consecutive user messages. For a plain input string it prepends the note to that input. Raw generation templates may skip injection. Cache reuse depends on the engine.

The console counts reported usage and fenced code blocks. Missing token counts remain unknown. A code block does not mean a file changed. The proxy supports JSON chat requests, SSE and Ollama NDJSON. Requests above 64 MiB are rejected. Frames above 2 MiB pass through without usage inspection.

## Connect an agent

Approve each listed project integration separately. The terminal equivalent for one host is `vcpn setup --connect codex`. Other choices are `claude`, `opencode` and `cursor`. A Python 3.10 installation may need `tomli` for existing Codex TOML. Keep project-specific registration files out of shared commits.

VCPN backs up supported settings before adding its entry. Restart the host with the installed `vcpn` on its PATH, approve the server if asked and call `vcpn_progress`. Registration, initialization and tool requests are distinct. [Manual MCP setup](MCP.md) is available for other hosts. Only opt into `--share-task` if the host may receive your goals, decisions, paths and check names.

## Disconnect or uninstall

Run `python -m vcpn uninstall` in the original environment and user profile to clean up native registrations and remove the package. On Windows this command waits for the result.

- `vcpn disconnect` stops this project's service, revokes its approvals and proxy key, and removes managed registrations. `vcpn disconnect --all` covers this user's registered projects.
- `vcpn uninstall` asks for confirmation, disconnects registered projects and then removes the package from the active environment. **Plain pip uninstall skips connection cleanup.** If you already used pip, reinstall the same wheel under the same account and use the VCPN command.
- Later unrelated settings stay in place. A conflicting change to a managed entry can stop removal. Keep the private backups and inspect the entry before retrying. Restore any manually configured endpoint or MCP entry yourself.
- Disconnecting removes agent enrollment and the shared notes. Projects, capsules, private console notes, snapshots and optional dependencies remain. Keep the private workspace store outside version control. If you use `VCPN_HOME`, keep it unchanged through cleanup.

### Saved structural diagnostics in local chat

Approve the current reference in the Structure panel. Connect an operator-controlled
local engine and check the context and saved diagnostics controls.
The next chat request compares the live saved files to that reference and can include
a scoped suggestion. The console chat sends one question at a time. It never saves
responses into project files. External chat clients must support a custom authenticated
API endpoint for the relay. The permission expires when the connection is closed.

