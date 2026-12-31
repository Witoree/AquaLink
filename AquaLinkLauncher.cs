using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("AquaLink")]
[assembly: AssemblyDescription("AquaLink 6.0.0 — baixar, converter e criar GIFs")]
[assembly: AssemblyCompany("AquaLink")]
[assembly: AssemblyProduct("AquaLink")]
[assembly: AssemblyVersion("6.0.0.0")]
[assembly: AssemblyFileVersion("6.0.0.0")]

internal sealed class BundleFile
{
    internal string Name;
    internal string Hash;
    internal long Size;
}

internal sealed class PrepareWindow : Form
{
    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);
    private readonly Label status;
    private readonly ProgressBar progress;
    private int lastReported = -1;
    internal PrepareWindow()
    {
        Text = "AquaLink 6.0.0";
        ClientSize = new Size(464, 208);
        AutoScaleMode = AutoScaleMode.Dpi;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        StartPosition = FormStartPosition.CenterScreen;
        ControlBox = false;
        BackColor = Color.FromArgb(15, 32, 48);
        ForeColor = Color.FromArgb(224, 245, 249);
        Font = new Font("Segoe UI", 10);
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        Panel accent = new Panel();
        accent.BackColor = Color.FromArgb(76, 204, 219);
        accent.Dock = DockStyle.Top;
        accent.Height = 4;
        Controls.Add(accent);
        Label title = new Label();
        title.Text = "AquaLink";
        title.Font = new Font("Segoe UI", 21, FontStyle.Bold);
        title.Location = new Point(24, 20);
        title.Size = new Size(390, 40);
        Controls.Add(title);
        Label subtitle = new Label();
        subtitle.Text = "6.0.0  /  BAIXAR · CONVERTER · CRIAR GIFS";
        subtitle.Font = new Font("Segoe UI", 8, FontStyle.Bold);
        subtitle.ForeColor = Color.FromArgb(76, 204, 219);
        subtitle.Location = new Point(27, 66);
        subtitle.Size = new Size(410, 20);
        Controls.Add(subtitle);
        status = new Label();
        status.Text = "Preparando esta versão para você…";
        status.ForeColor = Color.FromArgb(160, 198, 210);
        status.Location = new Point(26, 104);
        status.Size = new Size(410, 23);
        Controls.Add(status);
        progress = new ProgressBar();
        progress.Location = new Point(27, 143);
        progress.Size = new Size(410, 10);
        progress.Style = ProgressBarStyle.Continuous;
        Controls.Add(progress);
        Label hint = new Label();
        hint.Text = "Só na primeira vez. Depois, o AquaLink abre direto.";
        hint.Font = new Font("Segoe UI", 8);
        hint.ForeColor = Color.FromArgb(160, 198, 210);
        hint.Location = new Point(26, 171);
        hint.Size = new Size(410, 22);
        Controls.Add(hint);
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        try
        {
            int dark = 1;
            int caption = 15 | (32 << 8) | (48 << 16);
            int text = 224 | (245 << 8) | (249 << 16);
            DwmSetWindowAttribute(Handle, 20, ref dark, 4);
            DwmSetWindowAttribute(Handle, 35, ref caption, 4);
            DwmSetWindowAttribute(Handle, 36, ref text, 4);
        }
        catch (DllNotFoundException) { }
        catch (EntryPointNotFoundException) { }
    }

    internal void Report(long completed, long total)
    {
        if (!IsHandleCreated || IsDisposed) return;
        int value = total == 0 ? 100 : (int)Math.Min(100, completed * 100 / total);
        // Large bundles report for each copied block. Queue only percentage
        // changes so disk work cannot fill the UI queue with duplicate updates.
        if (Interlocked.Exchange(ref lastReported, value) == value) return;
        BeginInvoke((Action)delegate
        {
            if (IsDisposed) return;
            progress.Value = value;
            status.Text = "Preparando esta versão para você…  " + value + "%";
        });
    }
}

internal static class AquaLinkLauncher
{
    private static readonly Assembly Self = Assembly.GetExecutingAssembly();
    private static string InstallRoot;
    private static string Target;

    [STAThread]
    private static int Main(string[] args)
    {
        bool prepareOnly = Array.IndexOf(args, "--aqualink-prepare-only") >= 0;
        bool wait = Array.IndexOf(args, "--aqualink-wait") >= 0;
        try
        {
            string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if (String.IsNullOrEmpty(local)) local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (String.IsNullOrEmpty(local)) throw new IOException("A pasta de aplicativos do usuário não está disponível.");
            InstallRoot = Path.GetFullPath(Path.Combine(local, "AquaLink", "app"));
            Target = Path.Combine(InstallRoot, BuildInfo.Version + "-" + BuildInfo.PayloadHash.Substring(0, 16));
            List<BundleFile> files = ReadManifest();
            if (!Ready(files))
            {
                bool acquired = false;
                using (Mutex mutex = new Mutex(false, "Local\\AquaLinkPrepare-" + BuildInfo.PayloadHash.Substring(0, 24)))
                {
                    try
                    {
                        try { acquired = mutex.WaitOne(TimeSpan.FromMinutes(3)); }
                        catch (AbandonedMutexException) { acquired = true; }
                        if (!acquired) throw new IOException("Outra abertura ainda está preparando o AquaLink. Tente novamente em instantes.");
                        if (!Ready(files))
                        {
                            if (prepareOnly) Extract(files, null);
                            else PrepareWithProgress(files);
                        }
                    }
                    finally { if (acquired) mutex.ReleaseMutex(); }
                }
            }
            if (prepareOnly) return 0;
            List<string> forwarded = new List<string>();
            foreach (string arg in args)
                if (arg != "--aqualink-wait" && arg != "--aqualink-prepare-only") forwarded.Add(Quote(arg));
            ProcessStartInfo start = new ProcessStartInfo(Path.Combine(Target, "AquaLink.exe"), String.Join(" ", forwarded.ToArray()));
            start.WorkingDirectory = Target;
            start.UseShellExecute = false;
            using (Process child = Process.Start(start))
            {
                if (child == null) throw new IOException("Não foi possível iniciar o AquaLink.");
                if (wait) { child.WaitForExit(); return child.ExitCode; }
            }
            return 0;
        }
        catch (Exception error)
        {
            if (!prepareOnly)
                MessageBox.Show("Não foi possível abrir o AquaLink.\n\n" + error.Message + "\n\nVocê também pode usar a versão portátil em ZIP.",
                    "AquaLink 6.0.0", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static List<BundleFile> ReadManifest()
    {
        List<BundleFile> files = new List<BundleFile>();
        using (Stream resource = Self.GetManifestResourceStream("AquaLink.Manifest"))
        {
            if (resource == null) throw new IOException("O pacote está incompleto.");
            using (StreamReader reader = new StreamReader(resource, Encoding.UTF8))
            {
                string line;
                while ((line = reader.ReadLine()) != null)
                {
                    string[] parts = line.Split('\t');
                    long size;
                    if (parts.Length != 3 || parts[0].Length != 64 || !Int64.TryParse(parts[1], out size) || size < 0)
                        throw new IOException("A lista de arquivos do pacote é inválida.");
                    files.Add(new BundleFile { Hash = parts[0], Size = size, Name = parts[2] });
                }
            }
        }
        if (files.Count == 0 || !files.Exists(delegate(BundleFile f) { return f.Name == "AquaLink.exe"; }))
            throw new IOException("O pacote não contém o aplicativo.");
        return files;
    }

    private static string Inside(string root, string name)
    {
        if (Path.IsPathRooted(name) || name.IndexOf(':') >= 0) throw new IOException("Caminho inválido no pacote.");
        string prefix = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        string result = Path.GetFullPath(Path.Combine(root, name.Replace('/', Path.DirectorySeparatorChar)));
        if (!result.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) throw new IOException("Caminho fora da pasta do pacote.");
        return result;
    }

    private static bool Ready(List<BundleFile> files)
    {
        try
        {
            string marker = Path.Combine(Target, ".aqualink-ready");
            if (!File.Exists(marker) || File.ReadAllText(marker) != BuildInfo.PayloadHash) return false;
            foreach (BundleFile file in files)
            {
                FileInfo actual = new FileInfo(Inside(Target, file.Name));
                if (!actual.Exists || actual.Length != file.Size) return false;
            }
            return true;
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    private static void PrepareWithProgress(List<BundleFile> files)
    {
        Application.EnableVisualStyles();
        Exception failure = null;
        using (PrepareWindow window = new PrepareWindow())
        {
            window.Shown += delegate
            {
                Thread worker = new Thread(delegate()
                {
                    try { Extract(files, window.Report); }
                    catch (Exception error) { failure = error; }
                    finally { window.BeginInvoke((Action)delegate { window.Close(); }); }
                });
                worker.IsBackground = true;
                worker.Start();
            };
            Application.Run(window);
        }
        if (failure != null) throw failure;
    }

    private static void Extract(List<BundleFile> files, Action<long, long> report)
    {
        Directory.CreateDirectory(InstallRoot);
        string stage = Inside(InstallRoot, ".preparing-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        long total = 0;
        foreach (BundleFile file in files) total = checked(total + file.Size);
        long completed = 0;
        try
        {
            using (Stream payload = Self.GetManifestResourceStream("AquaLink.Payload"))
            {
                if (payload == null) throw new IOException("Os arquivos do aplicativo estão ausentes.");
                using (ZipArchive archive = new ZipArchive(payload, ZipArchiveMode.Read))
                {
                    if (archive.Entries.Count != files.Count) throw new IOException("O pacote contém arquivos inesperados.");
                    byte[] buffer = new byte[1024 * 1024];
                    foreach (BundleFile file in files)
                    {
                        ZipArchiveEntry entry = archive.GetEntry(file.Name);
                        if (entry == null || entry.Length != file.Size) throw new IOException("Arquivo ausente ou inválido: " + file.Name);
                        string destination = Inside(stage, file.Name);
                        Directory.CreateDirectory(Path.GetDirectoryName(destination));
                        using (Stream input = entry.Open())
                        using (FileStream output = new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                        using (SHA256 sha = SHA256.Create())
                        {
                            int count;
                            long written = 0;
                            while ((count = input.Read(buffer, 0, buffer.Length)) > 0)
                            {
                                written += count;
                                if (written > file.Size) throw new IOException("O arquivo excedeu o tamanho esperado.");
                                output.Write(buffer, 0, count);
                                sha.TransformBlock(buffer, 0, count, null, 0);
                                completed += count;
                                if (report != null) report(completed, total);
                            }
                            sha.TransformFinalBlock(new byte[0], 0, 0);
                            string actual = BitConverter.ToString(sha.Hash).Replace("-", "").ToLowerInvariant();
                            if (written != file.Size || actual != file.Hash) throw new IOException("Falha ao verificar: " + file.Name);
                        }
                    }
                }
            }
            File.WriteAllText(Path.Combine(stage, ".aqualink-ready"), BuildInfo.PayloadHash);
            if (Directory.Exists(Target))
                Directory.Move(Target, Inside(InstallRoot, ".previous-" + Guid.NewGuid().ToString("N")));
            Directory.Move(stage, Target);
            stage = null;
        }
        finally
        {
            // Only our newly generated staging directory is eligible for cleanup.
            if (stage != null && Path.GetFileName(stage).StartsWith(".preparing-", StringComparison.Ordinal)
                && Path.GetDirectoryName(Path.GetFullPath(stage)).Equals(InstallRoot, StringComparison.OrdinalIgnoreCase))
            {
                try { Directory.Delete(stage, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
            }
        }
    }

    private static string Quote(string value)
    {
        StringBuilder result = new StringBuilder("\"");
        int backslashes = 0;
        foreach (char character in value)
        {
            if (character == '\\') { backslashes++; continue; }
            if (character == '"') result.Append('\\', backslashes * 2 + 1).Append('"');
            else result.Append('\\', backslashes).Append(character);
            backslashes = 0;
        }
        return result.Append('\\', backslashes * 2).Append('"').ToString();
    }
}
