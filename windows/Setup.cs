using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class Installation
{
    private readonly string root;
    private readonly string app;
    private readonly string data;

    internal Installation()
    {
        var local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (String.IsNullOrEmpty(local) || local.Length < 4 || local[1] != ':' ||
            local[2] != Path.DirectorySeparatorChar || Path.GetFullPath(local) != local)
            throw new IOException("A local per-user application folder is required.");
        root = Path.Combine(local, "VCPN");
        app = Path.Combine(root, "app-" + Build.Version);
        data = Path.Combine(root, "data-" + Build.Version);
    }

    internal bool Installed { get { return Directory.Exists(app); } }

    internal string Run(string action)
    {
        using (var mutex = new Mutex(false, @"Local\VCPN-" + HashText(root.ToUpperInvariant())))
        {
            try { if (!mutex.WaitOne(0)) throw new IOException("VCPN setup is already running."); }
            catch (AbandonedMutexException) { }
            try { return RunLocked(action); }
            finally { mutex.ReleaseMutex(); }
        }
    }

    private string RunLocked(string action)
    {
        CheckPath(root);
        CheckPath(app);
        CheckPath(data);
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var payload = new ZipArchive(stream, ZipArchiveMode.Read))
        {
            if (action == "install")
            {
                if (Installed) Verify(payload, app);
                else Install(payload);
                return Python(app, "-m vcpn demo");
            }
            if (action == "remove" && !Installed) return "VCPN is already removed.";
            Verify(payload, app);
            if (action == "codex" || action == "claude") return Python(app, "-m winsetup " + action);
            if (action != "remove") throw new ArgumentException("Unknown setup action.");
            var result = Python(app, "-m winsetup remove");
            Verify(payload, app);
            var retired = app + ".removed-" + Guid.NewGuid().ToString("N");
            Directory.Move(app, retired);
            DeleteOwned(payload, retired);
            if (Directory.Exists(root) && !Directory.EnumerateFileSystemEntries(root).Any()) Directory.Delete(root);
            return result + "\r\nVCPN application files removed.";
        }
    }

    private void Install(ZipArchive payload)
    {
        Directory.CreateDirectory(root);
        var staging = app + ".new-" + Guid.NewGuid().ToString("N");
        Directory.CreateDirectory(staging);
        try
        {
            foreach (var entry in payload.Entries)
            {
                var path = EntryPath(staging, entry.FullName);
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path);
            }
            Verify(payload, staging);
            Directory.Move(staging, app);
        }
        finally
        {
            if (Directory.Exists(staging)) DeleteOwned(payload, staging);
        }
    }

    private static string EntryPath(string folder, string name)
    {
        if (name.Split('/').Any(part => part == "" || part == "." || part == ".." ||
            part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || part.EndsWith(" ") || part.EndsWith(".")))
            throw new IOException("Invalid path in the installer payload.");
        return Path.Combine(folder, name.Replace('/', Path.DirectorySeparatorChar));
    }

    private static void CheckPath(string path)
    {
        try
        {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("VCPN setup requires a folder without Windows links or junctions.");
        }
        catch (FileNotFoundException) { }
        catch (DirectoryNotFoundException) { }
        var parent = Path.GetDirectoryName(path);
        if (parent != null) CheckPath(parent);
    }

    private static string HashText(string text)
    {
        using (var hash = SHA256.Create())
            return BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(text))).Replace("-", "");
    }

    private static void Verify(ZipArchive payload, string folder)
    {
        var allowedFiles = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var allowedDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        using (var hash = SHA256.Create())
        {
            foreach (var entry in payload.Entries)
            {
                var path = EntryPath(folder, entry.FullName);
                CheckPath(path);
                allowedFiles.Add(path);
                for (var parent = Path.GetDirectoryName(path); parent != folder; parent = Path.GetDirectoryName(parent))
                    allowedDirs.Add(parent);
                using (var expected = entry.Open())
                using (var actual = File.OpenRead(path))
                    if (actual.Length != entry.Length || !hash.ComputeHash(actual).SequenceEqual(hash.ComputeHash(expected)))
                        throw new IOException("An installed file was changed. The setup did not replace or remove it.");
            }
        }
        CheckTree(folder, allowedFiles, allowedDirs);
    }

    private static void CheckTree(string folder, HashSet<string> files, HashSet<string> dirs)
    {
        foreach (var path in Directory.EnumerateFileSystemEntries(folder))
        {
            if (files.Contains(path)) continue;
            if (!dirs.Contains(path)) throw new IOException("An unrelated file is inside the installation folder. Move it out before uninstalling.");
            CheckPath(path);
            CheckTree(path, files, dirs);
        }
    }

    private static void DeleteOwned(ZipArchive payload, string folder)
    {
        var dirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in payload.Entries)
        {
            var path = EntryPath(folder, entry.FullName);
            CheckPath(path);
            if (File.Exists(path)) File.Delete(path);
            for (var parent = Path.GetDirectoryName(path); parent != folder; parent = Path.GetDirectoryName(parent)) dirs.Add(parent);
        }
        foreach (var dir in dirs.OrderByDescending(path => path.Length))
            if (Directory.Exists(dir)) Directory.Delete(dir);
        Directory.Delete(folder);
    }

    private string Python(string folder, string arguments)
    {
        var info = new ProcessStartInfo(Path.Combine(folder, "runtime", "python.exe"), "-I -B -X utf8 " + arguments);
        info.WorkingDirectory = folder;
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.RedirectStandardOutput = true;
        info.RedirectStandardError = true;
        info.StandardOutputEncoding = Encoding.UTF8;
        info.StandardErrorEncoding = Encoding.UTF8;
        info.EnvironmentVariables["VCPN_HOME"] = data;
        info.EnvironmentVariables["NoDefaultCurrentDirectoryInExePath"] = "1";
        using (var process = Process.Start(info))
        {
            var output = process.StandardOutput.ReadToEndAsync();
            var errors = process.StandardError.ReadToEndAsync();
            if (!process.WaitForExit(120000))
            {
                process.Kill();
                throw new IOException("The setup action did not finish. Review the agent settings before retrying.");
            }
            if (process.ExitCode != 0) throw new IOException((errors.Result + "\n" + output.Result).Trim());
            return output.Result.Trim();
        }
    }
}

internal sealed class SetupWindow : Form
{
    private static readonly bool Ko = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ko";
    private readonly Installation install;
    private readonly Button demo, codex, claude, remove;
    private readonly Label state;
    private readonly TextBox details;
    private bool busy;
    private bool demoReady;

    private static string TextFor(string ko, string en) { return Ko ? ko : en; }

    internal SetupWindow(Installation install)
    {
        this.install = install;
        Text = "VCPN Setup · " + Build.Version;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(700, 385);
        MinimumSize = new Size(660, 385);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Segoe UI", 10);
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 5, Padding = new Padding(20) };
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 52));
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 48));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
        layout.Controls.Add(new Label { Text = "VCPN", Dock = DockStyle.Fill, Font = new Font(Font.FontFamily, 18, FontStyle.Bold) }, 0, 0);
        layout.Controls.Add(new Label { Text = TextFor("이 Windows 계정에 설치하고 VCPN 오프라인 체험을 시작합니다.\nCodex와 Claude Code는 필요할 때 아래에서 연결하세요.", "Installs for this Windows account and starts the VCPN offline demo.\nConnect Codex or Claude Code below if you use them."), Dock = DockStyle.Fill }, 0, 1);
        var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill };
        demo = AddButton(buttons, TextFor("데모 다시 실행", "Run demo"), "install");
        codex = AddButton(buttons, TextFor("Codex 연결", "Connect Codex"), "codex");
        claude = AddButton(buttons, TextFor("Claude Code 연결", "Connect Claude Code"), "claude");
        remove = AddButton(buttons, TextFor("제거", "Uninstall"), "remove");
        layout.Controls.Add(buttons, 0, 2);
        details = new TextBox { Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, BackColor = Color.White };
        layout.Controls.Add(details, 0, 3);
        state = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.BottomLeft };
        layout.Controls.Add(state, 0, 4);
        Controls.Add(layout);
        Shown += async delegate { await Do("install"); };
        FormClosing += (sender, args) => { if (busy) args.Cancel = true; };
    }

    private Button AddButton(FlowLayoutPanel parent, string label, string action)
    {
        var button = new Button { Text = label, AutoSize = true, Height = 32 };
        button.Click += async delegate
        {
            if (action == "remove" && MessageBox.Show(this,
                TextFor("관리형 연결을 원복하고 이 버전을 제거할까요? 프로젝트와 스냅샷은 보존됩니다.", "Remove this build and undo its managed connections? Project files and snapshots are kept."),
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
            await Do(action);
        };
        parent.Controls.Add(button);
        return button;
    }

    private async Task Do(string action)
    {
        if (busy) return;
        busy = true;
        demo.Enabled = codex.Enabled = claude.Enabled = remove.Enabled = false;
        state.Text = TextFor("작업 중입니다…", "Working…");
        try
        {
            var output = await Task.Run(() => install.Run(action));
            if (action == "install")
            {
                if (!output.Contains("Revision preserved.") || !output.Contains("Both checks passed (2/2)"))
                    throw new IOException(output);
                details.Text = TextFor(
                    "프로젝트 목표와 통과 기준을 저장했습니다.\r\n기존 기능을 깨뜨리는 변경을 차단했습니다.\r\n새 세션에서 인계 후 검증을 통과했습니다 (2/2).",
                    "Saved the project goal and passing checks.\r\nBlocked a change that broke an existing check.\r\nResumed in a new session and passed both checks (2/2).");
                demoReady = true;
            }
            else details.Text = output;
            if (action == "remove") demoReady = false;
            state.Text = action == "install" ? TextFor("설치 및 오프라인 데모 완료", "Installation and offline demo complete") : TextFor("완료", "Done");
        }
        catch (Exception error)
        {
            details.Text = error.Message;
            state.Text = TextFor("작업을 완료하지 못했습니다. 위 메시지를 확인하세요.", "Action failed. See details above.");
        }
        finally
        {
            busy = false;
            demo.Enabled = true;
            remove.Enabled = install.Installed;
            codex.Enabled = claude.Enabled = remove.Enabled && demoReady;
        }
    }
}

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            var install = new Installation();
            if (args.Length == 2 && args[0] == "--action")
            {
                WriteResult(Console.OpenStandardOutput(), install.Run(args[1]));
                return 0;
            }
            if (args.Length != 0) return 2;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupWindow(install));
            return 0;
        }
        catch (Exception error)
        {
            if (args.Length == 0) MessageBox.Show(error.Message, "VCPN Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            else WriteResult(Console.OpenStandardError(), error.Message);
            return 1;
        }
    }

    private static void WriteResult(Stream stream, string message)
    {
        using (var writer = new StreamWriter(stream, new UTF8Encoding(false))) writer.WriteLine(message);
    }
}
