// 深寻 ShenXun Agent 卸载程序（由安装包生成到安装目录里）
// 编译：csc /target:winexe /codepage:65001 /out:ShenXunUninstall.exe uninstall.cs /win32icon:icon.ico
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;
using Microsoft.Win32;

class Uninstall
{
    const string APP_NAME = "深寻 ShenXun Agent";
    const string REG_KEY = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\ShenXunAgent";

    static string ShortcutPath(Environment.SpecialFolder folder, string name)
    {
        return Path.Combine(Environment.GetFolderPath(folder), name + ".lnk");
    }

    [STAThread]
    static void Main()
    {
        Application.EnableVisualStyles();
        string dir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        var r = MessageBox.Show(
            "确定要卸载 " + APP_NAME + " 吗？\n\n" + dir +
            "\n\n聊天记录及记忆\\ 和 主文件\\projects\\ 里的内容也一起删除，删掉就找不回来了。",
            "卸载 " + APP_NAME, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2);
        if (r != DialogResult.Yes) return;

        try
        {
            File.Delete(ShortcutPath(Environment.SpecialFolder.DesktopDirectory, "深寻"));
            string smDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "深寻");
            File.Delete(Path.Combine(smDir, "深寻.lnk"));
            File.Delete(Path.Combine(smDir, "卸载深寻.lnk"));
            try { Directory.Delete(smDir, true); } catch { }
            Registry.CurrentUser.DeleteSubKeyTree(REG_KEY, false);
        }
        catch { }

        // 自己删自己：交给 cmd 延时执行
        var psi = new ProcessStartInfo("cmd.exe",
            "/c ping -n 4 127.0.0.1 >nul & rd /s /q \"" + dir + "\"")
        {
            CreateNoWindow = true,
            UseShellExecute = false,
            WindowStyle = ProcessWindowStyle.Hidden
        };
        try { Process.Start(psi); } catch { }
        MessageBox.Show("已卸载。目录会在几秒内被清空。", APP_NAME, MessageBoxButtons.OK, MessageBoxIcon.Information);
    }
}
