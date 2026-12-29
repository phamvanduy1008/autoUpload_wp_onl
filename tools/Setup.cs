using System;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Diagnostics;
using System.Windows.Forms;

class Setup {
    const string Name = "Catalogue Studio";
    [STAThread]
    static int Main(string[] args) {
        bool test = args.Length == 1 && args[0] == "--self-test";
        string root = test ? Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")) :
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CatalogueStudio");
        try {
            if (!test && MessageBox.Show("Cài Catalogue Studio 1.0.0-rc.3 cho tài khoản Windows này?\n" + root +
                "\nDữ liệu được lưu riêng trong workspace. Hãy đóng ứng dụng trước khi tiếp tục.",
                Name, MessageBoxButtons.OKCancel) != DialogResult.OK) return 0;
            if (!test && Process.GetProcessesByName("CatalogueStudio").Length != 0)
                throw new Exception("Hãy đóng Catalogue Studio rồi mở lại bộ cài.");
            string workspace = Path.Combine(root,"workspace");
            Directory.CreateDirectory(workspace);
            if(test) {
                string marker = Path.Combine(workspace,"retained.txt");
                File.WriteAllText(marker,"keep");
                Install(root);
                Install(root);
                if(File.ReadAllText(marker)!="keep") throw new Exception("Workspace changed");
                return 0;
            }
            string data = Path.Combine(workspace,"automation_data");
            if (Directory.Exists(data)) {
                string backup = Path.Combine(root,"before-update-"+DateTime.Now.ToString("yyyyMMdd-HHmmss-fff")+".zip");
                ZipFile.CreateFromDirectory(workspace,backup,CompressionLevel.Fastest,false);
            }
            string app = Install(root);
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            dynamic link = shell.CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),Name+".lnk"));
            link.TargetPath = app;
            link.WorkingDirectory = workspace;
            link.Save();
            MessageBox.Show("Đã cài xong. Mở Catalogue Studio từ Desktop.\nDữ liệu: "+workspace,Name);
            return 0;
        } catch(Exception ex) {
            if(!test) MessageBox.Show(ex.Message,Name,MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        } finally {
            if(test && Directory.Exists(root)) Directory.Delete(root,true);
        }
    }

    static string Install(string root) {
        string folder = Path.Combine(root,"versions","1.0.0-rc.3-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        using(Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("bundle.zip"))
        using(ZipArchive zip = new ZipArchive(stream,ZipArchiveMode.Read)) {
            zip.ExtractToDirectory(folder);
        }
        string app = Path.Combine(folder,"CatalogueStudio.exe");
        if(!File.Exists(app) || !Directory.Exists(Path.Combine(folder,"_internal")))
            throw new Exception("Bộ cài thiếu tệp.");
        File.WriteAllText(Path.Combine(folder,"installed.flag"),"1");
        var start = new ProcessStartInfo(app,"--self-check");
        start.UseShellExecute=false;
        start.CreateNoWindow=true;
        start.EnvironmentVariables.Remove("CATALOGUE_WORKSPACE");
        using(Process proc = Process.Start(start)) {
            proc.WaitForExit();
            if(proc.ExitCode!=0) throw new Exception("Không thể khởi động phiên bản mới.");
        }
        return app;
    }
}
