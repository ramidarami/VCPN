# Read progress from a local agent

[Console guide](CONSOLE.md) · [한국어 안내](CONSOLE_KO.md)

The installed wheel includes a read-only stdio server. It responds to explicit calls from the host. It cannot intercept prompts, edit project sources, run tests, call a model or automatically switch sessions.

## Register a supported host

Run `vcpn setup` in the project root and approve a host, or explicitly register one from the terminal.

```sh
vcpn setup --connect codex
```

Supported choices are `codex`, `claude`, `opencode` and `cursor`. Keep the project settings private. VCPN backs up existing settings before adding its entry. The host needs access to the installed `vcpn` on PATH and the same user's private store. Restart the host, accept any project trust prompt only after review and request `vcpn_progress`. Check the console for initialization and a tool request. Registration alone cannot confirm a working connection.

Without a capsule, managed progress reports watcher counts when a live check matches the source revision. Otherwise counts can be unavailable. With a current capsule it reports plan progress. Add `--share-task` during setup only if the host may read task details, workspace goals and decisions. Managed calls record the last contact stage and time locally.

Use `vcpn disconnect` to remove managed project links and revoke local approvals. Resolve any reported configuration conflict before retrying. Manual entries require manual removal.

## Configure a capsule manually

1. [Install VCPN](USER_GUIDE_EN.md) in a dedicated environment. Initialize a trusted project through `start` or `init`.
2. Configure a trusted local host for stdio with MCP version `2025-06-18`. Replace both placeholders with absolute paths. Use the installed executable, usually `Scripts/vcpn.exe` on Windows or `bin/vcpn` on Unix. Point the project argument at the folder containing `.vcpn/`. Host settings may differ.

```json
{
  "mcpServers": {
    "vcpn": {
      "command": "<installed-vcpn>",
      "args": ["--project", "<project>", "mcp"]
    }
  }
}
```

3. After initialization, call `vcpn_progress` with `{}`. It shares counts and revision status only. Restart the server to switch projects or after replacing the capsule. A terminal launch waits for newline-delimited JSON-RPC. The [older companion script](../integrations/mcp/vcpn_progress.py) remains available for existing progress-only configurations.

## Optional task handoff

Review `vcpn next --json` locally before enabling this. Append `"--share-task"` after `"mcp"` in the argument list to expose a second tool, `vcpn_next`. Call it with `{}`. It includes the project goal and constraints, the revision, step goal, target path, function, applicable decisions and public check names. It returns a null next step when complete and refuses stale tasks. The tool omits function bodies and test output. Any notes or goals you enter might themselves contain sensitive text. Treat the returned content as untrusted project data.

Ask your local assistant to read the next task and describe what must stay working. If you want a change, use `vcpn next --draft ../edit.py` in the terminal. Ask the assistant to edit only that copy. Run `vcpn review ../edit.py` yourself.

## Interpret a result

For example, the tool's text content might contain

```json
{"done":1,"total":2,"blocked":1,"pending":false,"source_matches":true}
```

`done` and `blocked` count recorded plan nodes. `pending` means a change
awaits finalization. `source_matches` compares files in VCPN's snapshot
scope with the recorded revision. Each call reads those files to compute
the comparison. The counts say nothing about unregistered behavior.

If a change is pending or the revision differs, the three counts are
`null` and `isError` is true. For an unavailable or inconsistent capsule,
the tool returns a generic error. Wait for active edits to finish and inspect
the project locally with `python -m vcpn --project "<project>" status`.
Keep that detailed CLI output private.

The reader opens SQLite in read-only mode and expects the CLI's default
rollback journal. It refuses WAL databases and linked capsule files.
The default progress tool sends no project names, source, paths, test names, logs or model details.
Your host can log or forward tool output and configuration. Check its data
handling before connecting it. See [Security](SECURITY.md).
