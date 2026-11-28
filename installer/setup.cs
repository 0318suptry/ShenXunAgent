// 深寻 ShenXun Agent 安装程序
// 编译：csc /target:winexe /codepage:65001 /out:ShenXunSetup.exe setup.cs /win32icon:icon.ico
// 安装包 = 本 exe + 追加在文件尾部的 payload.zip（自解析，不依赖外部解压工具）
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

static class Const
{
    public const string AppName = "深寻 ShenXun Agent";
    public const string Version = "1.0.4";
    public const string RegKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\ShenXunAgent";
    public const string MainExe = @"主文件\ShenXunAgent.exe";
    public const string UninstName = "卸载深寻.exe";
    public const string UninstB64 = "@@UNINST_B64@@";
}

// ---------- 极简 ZIP 解析（支持文件尾部追加 zip 的安装包） ----------
class MiniZip
{
    public sealed class Entry
    {
        public string Name;
        public int Method;
        public long CompSize;
        public long UncompSize;
        public long LocalOff;
    }

    readonly string _path;
    long _base;
    public readonly List<Entry> Entries = new List<Entry>();
    public long TotalUncompressed;

    public MiniZip(string path) { _path = path; }

    static byte[] ReadExact(Stream s, long count)
    {
        var buf = new byte[count];
        long read = 0;
        while (read < count)
        {
            int n = s.Read(buf, (int)read, (int)(count - read));
            if (n <= 0) throw new IOException("安装包数据不完整");
            read += n;
        }
        return buf;
    }

    static uint U32(byte[] b, int off) { return BitConverter.ToUInt32(b, off); }
    static ushort U16(byte[] b, int off) { return BitConverter.ToUInt16(b, off); }

    public void Open()
    {
        using (var fs = new FileStream(_path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
        {
            long len = fs.Length;
            int back = (int)Math.Min(len, 65557 + 8192);
            fs.Seek(len - back, SeekOrigin.Begin);
            byte[] tail = ReadExact(fs, back);

            int i = back - 22;
            for (; i >= 0; i--)
                if (tail[i] == 0x50 && tail[i + 1] == 0x4B && tail[i + 2] == 0x05 && tail[i + 3] == 0x06) break;
            if (i < 0) throw new InvalidDataException("安装包不自带数据（文件可能被截断）");

            long eocdAbs = len - back + i;
            long cdSize = U32(tail, i + 12);
            long cdOff = U32(tail, i + 16);
            _base = eocdAbs - cdOff - cdSize;

            fs.Seek(_base + cdOff, SeekOrigin.Begin);
            byte[] cd = ReadExact(fs, cdSize);

            int p = 0;
            while (p + 46 <= cd.Length && cd[p] == 0x50 && cd[p + 1] == 0x4B && cd[p + 2] == 0x01 && cd[p + 3] == 0x02)
            {
                var e = new Entry();
                int flags = U16(cd, p + 8);
                e.Method = U16(cd, p + 10);
                e.CompSize = U32(cd, p + 20);
                e.UncompSize = U32(cd, p + 24);
                int nameLen = U16(cd, p + 28);
                int extraLen = U16(cd, p + 30);
                int commentLen = U16(cd, p + 32);
                e.LocalOff = U32(cd, p + 42);
                string name = Encoding.UTF8.GetString(cd, p + 46, nameLen);
                if ((flags & 0x800) == 0)
                {
                    try { name = Encoding.GetEncoding(936).GetString(cd, p + 46, nameLen); } catch { }
                }
                e.Name = name.Replace('\\', '/');
                Entries.Add(e);
                TotalUncompressed += e.UncompSize;
                p += 46 + nameLen + extraLen + commentLen;
            }
        }
        if (Entries.Count == 0) throw new InvalidDataException("安装包内没有文件");
    }

    public void ExtractAll(string targetDir, List<Entry> which, Action<long> onBytes, Func<bool> cancelled)
    {
        using (var fs = new FileStream(_path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
        {
            foreach (var e in which)
            {
                if (cancelled != null && cancelled()) return;
                if (e.Name.EndsWith("/"))
                {
                    Directory.CreateDirectory(LP(Path.Combine(targetDir, e.Name.TrimEnd('/'))));
                    continue;
                }
                fs.Seek(_base + e.LocalOff, SeekOrigin.Begin);
                byte[] h = ReadExact(fs, 30);
                int nameLen = U16(h, 26);
                int extraLen = U16(h, 28);
                long dataPos = _base + e.LocalOff + 30 + nameLen + extraLen;
                fs.Seek(dataPos, SeekOrigin.Begin);

                string outPath = Path.Combine(targetDir, e.Name.Replace('/', '\\'));
                Directory.CreateDirectory(LP(Path.GetDirectoryName(outPath)));

                if (e.Method == 0)
                {
                    CopyRaw(fs, outPath, e.CompSize, onBytes);
                }
                else if (e.Method == 8)
                {
                    var ds = new DeflateStream(fs, CompressionMode.Decompress, true);
                    using (var ofs = new FileStream(LP(outPath), FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
                    {
                        byte[] buf = new byte[1 << 20];
                        long left = e.UncompSize;
                        while (left > 0)
                        {
                            int want = (int)Math.Min(buf.Length, left);
                            int n = ds.Read(buf, 0, want);
                            if (n <= 0) break;
                            ofs.Write(buf, 0, n);
                            left -= n;
                            if (onBytes != null) onBytes(n);
                        }
                    }
                    ds.Dispose();
                }
                else throw new InvalidDataException("不支持的压缩方式 " + e.Method);
            }
        }
    }

    static void CopyRaw(FileStream src, string outPath, long count, Action<long> onBytes)
    {
        using (var ofs = new FileStream(LP(outPath), FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
        {
            byte[] buf = new byte[1 << 20];
            long left = count;
            while (left > 0)
            {
                int want = (int)Math.Min(buf.Length, left);
                int n = src.Read(buf, 0, want);
                if (n <= 0) break;
                ofs.Write(buf, 0, n);
                left -= n;
                if (onBytes != null) onBytes(n);
            }
        }
    }

    static string LP(string p)
    {
        if (p == null) return null;
        if (p.Length >= 240 && !p.StartsWith(@"\\?\")) return @"\\?\" + p;
        return p;
    }
}

// ---------- 安装流程 ----------
static class Installer
{
    public static string DefaultDir
    {
        get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ShenXunAgent"); }
    }

    public static void CreateShortcut(string lnkPath, string target, string workDir, string icon, string desc)
    {
        string vbs =
            "Set s=CreateObject(\"WScript.Shell\")\r\n" +
            "Set l=s.CreateShortcut(\"" + lnkPath.Replace("\"", "\"\"") + "\")\r\n" +
            "l.TargetPath=\"" + target + "\"\r\n" +
            "l.WorkingDirectory=\"" + workDir + "\"\r\n" +
            "l.IconLocation=\"" + icon + ",0\"\r\n" +
            "l.Description=\"" + desc + "\"\r\n" +
            "l.WindowStyle=1\r\n" +
            "l.Save\r\n";
        string tmp = Path.Combine(Path.GetTempPath(), "sx_link_" + Guid.NewGuid().ToString("N") + ".vbs");
        File.WriteAllText(tmp, vbs, Encoding.Unicode);
        try
        {
            var psi = new ProcessStartInfo("cscript.exe", "//nologo \"" + tmp + "\"");
            psi.CreateNoWindow = true; psi.UseShellExecute = false;
            var p = Process.Start(psi); p.WaitForExit(15000);
        }
        finally { try { File.Delete(tmp); } catch { } }
    }

    public static void WriteRegistry(string dir)
    {
        using (var k = Registry.CurrentUser.CreateSubKey(Const.RegKey))
        {
            k.SetValue("DisplayName", Const.AppName);
            k.SetValue("DisplayVersion", Const.Version);
            k.SetValue("Publisher", "Suptry / ShenXun");
            k.SetValue("InstallLocation", dir);
            k.SetValue("DisplayIcon", Path.Combine(dir, Const.MainExe));
            k.SetValue("UninstallString", "\"" + Path.Combine(dir, Const.UninstName) + "\"");
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            int kb = 0;
            try { kb = (int)(DirSize(dir) / 1024); } catch { }
            k.SetValue("EstimatedSize", kb, RegistryValueKind.DWord);
        }
    }

    static long DirSize(string dir)
    {
        long sum = 0;
        try
        {
            foreach (var f in Directory.GetFiles(dir, "*", SearchOption.AllDirectories))
            { try { sum += new FileInfo(f).Length; } catch { } }
        }
        catch { }
        return sum;
    }

    public static void WriteUninstaller(string dir)
    {
        byte[] data = Convert.FromBase64String(Const.UninstB64);
        string p = Path.Combine(dir, Const.UninstName);
        File.WriteAllBytes(p, data);
    }

    public static void PostInstall(string dir, bool desktopIcon)
    {
        string main = Path.Combine(dir, "主文件");
        string exe = Path.Combine(dir, Const.MainExe);
        Directory.CreateDirectory(Path.Combine(dir, "聊天记录及记忆", "user"));
        Directory.CreateDirectory(Path.Combine(main, "projects"));

        string mem = Path.Combine(dir, "聊天记录及记忆", "user", "记忆.txt");
        if (!File.Exists(mem))
            File.WriteAllText(mem, "# 长期记忆\r\n\r\n（Agent 认为值得长期记住的事会记在这里）\r\n", Encoding.UTF8);

        WriteUninstaller(dir);

        if (desktopIcon)
        {
            CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "深寻.lnk"),
                exe, main, exe, "深寻 ShenXun Agent");
        }
        string programs = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "深寻");
        Directory.CreateDirectory(programs);
        CreateShortcut(Path.Combine(programs, "深寻.lnk"), exe, main, exe, "深寻 ShenXun Agent");
        CreateShortcut(Path.Combine(programs, "卸载深寻.lnk"), Path.Combine(dir, Const.UninstName), dir,
            Path.Combine(dir, Const.UninstName), "卸载 深寻 ShenXun Agent");

        WriteRegistry(dir);
    }

    public static long FreeSpace(string dir)
    {
        try
        {
            string root = Path.GetPathRoot(Path.GetFullPath(dir));
            var di = new DriveInfo(root);
            return di.AvailableFreeSpace;
        }
        catch { return long.MaxValue; }
    }
}

// ---------- 界面 ----------
class SetupForm : Form
{
    TextBox txtDir;
    ProgressBar bar;
    Label lblStatus, lblPct, lblTitle, lblSub;
    TextBox log;
    Button btnInstall, btnBrowse, btnClose;
    CheckBox chkDesktop, chkLaunch;
    bool _busy;

    string _payloadPath;
    MiniZip _zip;
    long _total, _done;
    DateTime _t0;

    public SetupForm()
    {
        Text = Const.AppName + " 安装程序  v" + Const.Version;
        ClientSize = new Size(660, 460);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Microsoft YaHei UI", 9f);
        BackColor = Color.FromArgb(16, 22, 34);
        ForeColor = Color.FromArgb(226, 232, 240);

        lblTitle = new Label();
        lblTitle.Text = "深寻  ShenXun Agent";
        lblTitle.Font = new Font("Microsoft YaHei UI", 16f, FontStyle.Bold);
        lblTitle.ForeColor = Color.FromArgb(125, 211, 252);
        lblTitle.SetBounds(24, 16, 400, 34);

        lblSub = new Label();
        lblSub.Text = "桌面 Agent · 工作模式 / 普通对话 · 深度思考 · 联网搜索 · 逐字吐字\n"
            + "安装包已内置 Python 运行时、llama.cpp 启动库与 VC 运行库，装完即用。";
        lblSub.ForeColor = Color.FromArgb(148, 163, 184);
        lblSub.SetBounds(26, 54, 610, 44);

        var lblPath = new Label();
        lblPath.Text = "安装位置";
        lblPath.SetBounds(26, 112, 80, 20);
        lblPath.ForeColor = Color.FromArgb(148, 163, 184);

        txtDir = new TextBox();
        txtDir.SetBounds(26, 134, 520, 26);
        txtDir.Text = Installer.DefaultDir;
        txtDir.BackColor = Color.FromArgb(30, 41, 59);
        txtDir.ForeColor = Color.White;
        txtDir.BorderStyle = BorderStyle.FixedSingle;

        btnBrowse = new Button();
        btnBrowse.Text = "浏览…";
        btnBrowse.SetBounds(554, 133, 80, 28);
        btnBrowse.FlatStyle = FlatStyle.Flat;
        btnBrowse.FlatAppearance.BorderColor = Color.FromArgb(71, 85, 105);
        btnBrowse.Click += (s, e) =>
        {
            using (var d = new FolderBrowserDialog())
            {
                d.Description = "选择深寻的安装目录（建议放在非系统盘也行，但要有 400MB 空间）";
                d.SelectedPath = txtDir.Text;
                if (d.ShowDialog() == DialogResult.OK) txtDir.Text = d.SelectedPath;
            }
        };

        chkDesktop = new CheckBox();
        chkDesktop.Text = "创建桌面快捷方式";
        chkDesktop.Checked = true;
        chkDesktop.SetBounds(26, 170, 200, 24);
        chkDesktop.ForeColor = Color.FromArgb(203, 213, 225);

        chkLaunch = new CheckBox();
        chkLaunch.Text = "装完立即启动深寻";
        chkLaunch.Checked = true;
        chkLaunch.SetBounds(236, 170, 200, 24);
        chkLaunch.ForeColor = Color.FromArgb(203, 213, 225);

        bar = new ProgressBar();
        bar.SetBounds(26, 204, 608, 18);
        bar.Style = ProgressBarStyle.Continuous;

        lblStatus = new Label();
        lblStatus.Text = "准备就绪";
        lblStatus.SetBounds(26, 228, 470, 20);
        lblStatus.ForeColor = Color.FromArgb(148, 163, 184);

        lblPct = new Label();
        lblPct.Text = "0%";
        lblPct.SetBounds(560, 228, 74, 20);
        lblPct.TextAlign = ContentAlignment.MiddleRight;
        lblPct.ForeColor = Color.FromArgb(125, 211, 252);

        log = new TextBox();
        log.Multiline = true;
        log.ReadOnly = true;
        log.ScrollBars = ScrollBars.Vertical;
        log.SetBounds(26, 256, 608, 130);
        log.BackColor = Color.FromArgb(11, 16, 26);
        log.ForeColor = Color.FromArgb(148, 163, 184);
        log.BorderStyle = BorderStyle.FixedSingle;

        btnInstall = new Button();
        btnInstall.Text = "开始安装";
        btnInstall.SetBounds(438, 398, 110, 36);
        btnInstall.FlatStyle = FlatStyle.Flat;
        btnInstall.FlatAppearance.BorderSize = 0;
        btnInstall.BackColor = Color.FromArgb(14, 165, 233);
        btnInstall.ForeColor = Color.White;
        btnInstall.Click += (s, e) => StartInstall();

        btnClose = new Button();
        btnClose.Text = "退出";
        btnClose.SetBounds(558, 398, 76, 36);
        btnClose.FlatStyle = FlatStyle.Flat;
        btnClose.FlatAppearance.BorderColor = Color.FromArgb(71, 85, 105);
        btnClose.Click += (s, e) => { if (!_busy) Close(); };

        Controls.AddRange(new Control[] { lblTitle, lblSub, lblPath, txtDir, btnBrowse, chkDesktop, chkLaunch,
            bar, lblStatus, lblPct, log, btnInstall, btnClose });

        _payloadPath = Assembly.GetExecutingAssembly().Location;
        Task.Run(() => LoadZip());
    }

    void LoadZip()
    {
        try
        {
            var z = new MiniZip(_payloadPath);
            z.Open();
            _zip = z;
            _total = z.TotalUncompressed;
            Ui(() => Say(string.Format("安装包就绪：{0:N0} 个文件，解压后约 {1:N1} MB",
                z.Entries.Count, _total / 1048576.0)));
        }
        catch (Exception ex)
        {
            Ui(() => { Say("安装包读取失败：" + ex.Message); btnInstall.Enabled = false; });
        }
    }

    void Ui(Action a)
    {
        if (IsDisposed) return;
        if (InvokeRequired) BeginInvoke(a); else a();
    }

    void Say(string s)
    {
        log.AppendText(s + "\r\n");
    }

    void StartInstall()
    {
        if (_busy) return;
        if (_zip == null) { MessageBox.Show("安装包还没读完，请稍等。", Const.AppName); return; }

        string dir = txtDir.Text.Trim().TrimEnd('\\');
        if (dir.Length < 3) { MessageBox.Show("安装路径不对。", Const.AppName); return; }
        if (dir.Length > 120) { MessageBox.Show("路径太长，换短一点的。", Const.AppName); return; }

        long need = (long)(_total * 1.15) + (20L << 20);
        if (Installer.FreeSpace(dir) < need)
        { MessageBox.Show("这个盘空间不够，至少要再空出 " + (need / 1048576) + " MB。", Const.AppName); return; }

        bool upgrade = File.Exists(Path.Combine(dir, Const.MainExe));
        if (upgrade)
        {
            var r = MessageBox.Show("这个目录里已经有一份深寻了。\n\n继续的话：程序文件会被覆盖成 v" + Const.Version
                + "，但 config.json、聊天记录及记忆、projects 都会保留。\n\n继续吗？",
                "覆盖升级", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (r != DialogResult.Yes) return;
        }

        _busy = true;
        btnInstall.Enabled = false; btnBrowse.Enabled = false; btnClose.Enabled = false;
        bar.Value = 0; _done = 0; _t0 = DateTime.Now;

        Task.Run(() =>
        {
            try
            {
                Ui(() => Say("开始安装到 " + dir));
                Directory.CreateDirectory(dir);

                var skip = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                if (File.Exists(Path.Combine(dir, "主文件\\config.json")))
                {
                    skip.Add("主文件/config.json");
                    Ui(() => Say("保留已有 config.json（你的 API Key 和人设不会丢）"));
                }
                if (File.Exists(Path.Combine(dir, "聊天记录及记忆\\聊天记录.txt")))
                {
                    skip.Add("聊天记录及记忆/聊天记录.txt");
                    skip.Add("聊天记录及记忆/user/记忆.txt");
                    Ui(() => Say("保留已有聊天记录与长期记忆"));
                }

                var filtered = new List<MiniZip.Entry>();
                foreach (var e in _zip.Entries)
                    if (!skip.Contains(e.Name)) filtered.Add(e);

                ExtractFiltered(dir, filtered);

                if (!File.Exists(Path.Combine(dir, "主文件\\config.json")))
                    Ui(() => Say("写入默认 config.json（API Key 留空，进设置里填）"));

                Ui(() => Say("创建快捷方式与卸载入口…"));
                Installer.PostInstall(dir, chkDesktop.Checked);

                Ui(() =>
                {
                    bar.Value = 100; lblPct.Text = "100%";
                    lblStatus.Text = "安装完成";
                    Say(string.Format("完成：{0}，用时 {1:N0} 秒", dir, (DateTime.Now - _t0).TotalSeconds));
                    Say("下一步：打开深寻 → 设置 → 模型与 API，填自己的 base_url 与 API Key。");
                    btnClose.Text = "完成";
                    _busy = false;
                    btnClose.Enabled = true;
                });

                if (chkLaunch.Checked)
                {
                    var exe = Path.Combine(dir, Const.MainExe);
                    var work = Path.Combine(dir, "主文件");
                    if (File.Exists(exe))
                    {
                        var psi = new ProcessStartInfo(exe);
                        psi.WorkingDirectory = work;
                        Process.Start(psi);
                    }
                }
            }
            catch (Exception ex)
            {
                Ui(() =>
                {
                    Say("安装失败：" + ex.Message);
                    lblStatus.Text = "安装失败";
                    _busy = false; btnInstall.Enabled = true; btnBrowse.Enabled = true; btnClose.Enabled = true;
                });
            }
        });
    }

    void ExtractFiltered(string dir, List<MiniZip.Entry> entries)
    {
        long total = 0;
        foreach (var e in entries) total += e.UncompSize;
        _total = Math.Max(total, 1);

        _zip.ExtractAll(dir, entries, n =>
        {
            _done += n;
            if ((_done & 0xFFFFF) == 0 || _done >= _total)
            {
                int pct = (int)Math.Min(99, _done * 100 / _total);
                Ui(() =>
                {
                    if (pct > bar.Value) bar.Value = pct;
                    lblPct.Text = pct + "%";
                    double mb = _done / 1048576.0;
                    lblStatus.Text = string.Format("正在解压… {0:N0} MB / {1:N0} MB", mb, _total / 1048576.0);
                });
            }
        }, null);
    }
}

static class Program
{
    static string ArgValue(string[] args, string key, string def)
    {
        foreach (var a in args)
            if (a.StartsWith(key + "=", StringComparison.OrdinalIgnoreCase))
                return a.Substring(key.Length + 1).Trim('"');
        return def;
    }

    static int SilentInstall(string[] args)
    {
        string dir = ArgValue(args, "/dir", Installer.DefaultDir);
        var log = new StringBuilder();
        var sw = Stopwatch.StartNew();
        try
        {
            log.AppendLine("dir=" + dir);
            Directory.CreateDirectory(dir);
            var zip = new MiniZip(Assembly.GetExecutingAssembly().Location);
            zip.Open();
            log.AppendLine("entries=" + zip.Entries.Count + " raw=" + zip.TotalUncompressed);

            var list = new List<MiniZip.Entry>();
            bool keepCfg = File.Exists(Path.Combine(dir, "主文件\\config.json"));
            foreach (var e in zip.Entries)
            {
                if (keepCfg && e.Name == "主文件/config.json") continue;
                list.Add(e);
            }
            zip.ExtractAll(dir, list, null, null);
            Installer.PostInstall(dir, true);
            log.AppendLine("ok in " + sw.Elapsed.TotalSeconds.ToString("N1") + "s");
            File.WriteAllText(Path.Combine(Path.GetTempPath(), "shenxun_install.log"), log.ToString(), Encoding.UTF8);
            return 0;
        }
        catch (Exception ex)
        {
            log.AppendLine("FAIL " + ex);
            try { File.WriteAllText(Path.Combine(Path.GetTempPath(), "shenxun_install.log"), log.ToString(), Encoding.UTF8); } catch { }
            return 1;
        }
    }

    [STAThread]
    static void Main(string[] args)
    {
        if (args.Length > 0 && string.Equals(args[0], "/silent", StringComparison.OrdinalIgnoreCase))
        {
            Environment.Exit(SilentInstall(args));
            return;
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupForm());
    }
}



