# Windows one-click setup

[한국어](WINDOWS_SETUP_KO.md) · [VCPN Windows x64 setup](https://github.com/ramidarami/VCPN/releases/download/v0.1.0a13.dev22/VCPN-0.1.0a13.dev22-Windows-x64-Setup.exe)

1. Download and double-click the setup executable on Windows 10 or 11 x64. Use the `SHA256SUMS` file on the release page to check the download.
2. Setup installs for the current Windows user and starts the VCPN offline demo. The window shows that a regression was blocked, the project resumed in a new session, and both checks passed (2/2). Setup and the demo work offline with the bundled Python runtime. They do not need an existing Python installation, administrator rights, a GPU, or an API key.
3. To use an existing coding agent, choose **Connect Codex** or **Connect Claude Code**. This installs hooks only into the selected tool's local profile. Codex requires its CLI on `PATH`. For a custom Claude Code profile, launch Setup with the intended `CLAUDE_CONFIG_DIR`. An existing VCPN registration from another installation must be removed there before reconnecting.
4. Restart the agent. In Codex, review the hooks in `/hooks`. Register a reviewed project with `VCPN register: Preserve the existing public interfaces`. Setup does not approve hooks or trust your projects for execution.

Open the same setup executable again and select **Uninstall** to undo its managed connections and delete its application files. Use the original agent profiles. Project files, notes and snapshots stay on disk. A changed installation file or incomplete connection cleanup stops the operation so you can review it. Setup does not change `PATH` or install agents, Node.js, or Hyper-V. Windows may display a publisher warning because the setup executable is unsigned.

For the command line, run `vcpn.cmd` inside the versioned folder under `%LOCALAPPDATA%\VCPN`. The separate wheel installation is available for custom Python environments and optional features such as the `hyperv` extra. For JS/TS structure checks, install Node.js 20+ separately.

## Build setup from source

Build the matching VCPN wheel. Download `python-3.14.11-embed-amd64.zip` from the [Python 3.14.11 release](https://www.python.org/downloads/release/python-31411/). The build checks the official ZIP digest. Run from the source root on Windows with the .NET Framework C# compiler available.

```powershell
python windows/build_setup.py vcpn-0.1.0a13.dev22-py3-none-any.whl python-3.14.11-embed-amd64.zip VCPN-0.1.0a13.dev22-Windows-x64-Setup.exe
```
