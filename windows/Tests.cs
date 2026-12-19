using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Telecode {
    static class Tests {
        static void MustFail(Action action) {
            try { action(); } catch (InvalidDataException) { return; }
            throw new Exception("Unexpected trust");
        }
        [STAThread]
        public static int Main(string[] args) {
            string dist = args[0], root = args[1];
            var item = new JavaScriptSerializer().Deserialize<Release>(File.ReadAllText(Path.Combine(dist, Updates.Manifest)));
            string key = Updates.Resource("publisher");
            if (!item.Check(key, Updates.Repo, "0.0.0") || item.Check(key, Updates.Repo, Updates.Current) ||
                item.Check(key, Updates.Repo, "65535.0.0")) return 2;
            using (var file = File.OpenRead(Path.Combine(dist, Updates.Package))) item.Match(file);
            MustFail(() => item.Check(key, "different/repo", "0.0.0"));
            MustFail(() => item.Match(new MemoryStream(new byte[1])));
            item.Digest = new string('0', 64);
            MustFail(() => item.Check(key, Updates.Repo, "0.0.0"));
            Console.WriteLine("OK signed release, installer, rollback and tampering");
            var demo = new Profile { Name = "exemplo_bot", Project = @"C:\Projetos\Exemplo", Auto = true,
                                     Input = true, Token = "123456:" + new string('x',32) };
            demo.Save();
            if (Profile.Load().Token != demo.Token ||
                Encoding.UTF8.GetString(File.ReadAllBytes(Path.Combine(Profile.Root,"profile.bin"))).Contains(demo.Token))
                return 3;
            Profile.Forget();
            string hint = Path.Combine(Path.GetDirectoryName(Profile.Root), "desktop-import.bin");
            Directory.CreateDirectory(Path.Combine(Profile.Root,"data"));
            File.WriteAllText(Path.Combine(Profile.Root,"data","access_key.json"), "{}");
            var suggestion = new { Source = Profile.Root, Project = Profile.Root, Scope = "test", Input = true };
            File.WriteAllBytes(hint, ProtectedData.Protect(Encoding.UTF8.GetBytes(
                new JavaScriptSerializer().Serialize(suggestion)), null, DataProtectionScope.CurrentUser));
            if (!Profile.Suggestion().Input) return 5;
            File.Delete(hint);
            Console.WriteLine("OK migration hint");
            Console.WriteLine("OK DPAPI");
            using (var worker = new Worker(demo, "smoke", Path.Combine(root, "PipeProbe"))) {
                if (worker.Read(null).GetAwaiter().GetResult() != "SMOKE") return 4;
            }
            Console.WriteLine("OK local pipe and packaged Python");
            string auditRoot = Path.Combine(root, "SecurityProbe");
            using (var worker = new Worker(demo, "security", auditRoot, new { op = "pause" })) {
                if (worker.Read(null).GetAwaiter().GetResult() != "RECORDED") return 10;
            }
            using (var worker = new Worker(demo, "security", auditRoot, new { op = "history" })) {
                string output = worker.Read(null).GetAwaiter().GetResult();
                if (!output.StartsWith("AUDIT|") || output.Contains(demo.Token) ||
                    !output.Contains("Bloqueio tempor")) return 11;
            }
            Console.WriteLine("OK anonymous security audit through packaged bridge");
            var isolated = Path.Combine(root, "MigrationProbe");
            var legacy = Path.Combine(isolated, "clone ã");
            var data = Path.Combine(legacy, "data");
            var dest = Path.Combine(isolated, "TeleCodeAI", "Windows", "data");
            Directory.CreateDirectory(data);
            Directory.CreateDirectory(dest);
            File.WriteAllText(Path.Combine(data, "access_key.json"), "synthetic");
            var probe = new System.Diagnostics.ProcessStartInfo(
                Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"runtime\python.exe"),
                "-I -B -X utf8 -c \"from core.windows_import import transfer; from pathlib import Path; " +
                "import os; p=Path(os.environ['LOCALAPPDATA']); " +
                "assert transfer(p/'clone ã'/'data',p/'TeleCodeAI'/'Windows'/'data'," +
                "dict(Name='demo', Project='Projeto ç', Input=True, Migrated=True),b'synthetic')=='IMPORTED'\"") {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = AppDomain.CurrentDomain.BaseDirectory
            };
            probe.EnvironmentVariables["TELECODEAI_INSTALLED"] = "1";
            probe.EnvironmentVariables["LOCALAPPDATA"] = isolated;
            using (var process = System.Diagnostics.Process.Start(probe)) {
                process.WaitForExit();
                if (process.ExitCode != 0) return 6;
            }
            File.Copy(Path.Combine(Path.GetDirectoryName(dest), "profile.bin"), Path.Combine(Profile.Root, "profile.bin"));
            var migrated = Profile.Load();
            if (!migrated.Input || !migrated.Migrated || migrated.Project != "Projeto ç" || Profile.Suggestion() != null)
                return 7;
            Profile.Forget();
            Console.WriteLine("OK embedded Python to Windows DPAPI migration");
            var app = new Application();
            var shell = new Shell(demo);
            shell.TestProtection();
            Console.WriteLine("OK pause persistence, manual lock and restricted session expiry");
            var icon = (BitmapSource)shell.Preview("Bot").DataContext;
            if (icon.PixelWidth != 256 || icon.PixelHeight != 256) return 8;
            var iconPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "TelecodeAI.ico");
            var frames = new IconBitmapDecoder(new Uri(iconPath), BitmapCreateOptions.PreservePixelFormat,
                                               BitmapCacheOption.OnLoad).Frames;
            int[] sizes = { 16, 20, 24, 32, 40, 48, 64, 96, 128, 256 };
            if (frames.Count != sizes.Length) return 8;
            foreach (int size in sizes) {
                if (!frames.Any(f => f.PixelWidth == size && f.PixelHeight == size))
                    throw new InvalidDataException("Missing ICO frame: " + size);
                // WPF usa a imagem de 256 px. O seletor da bandeja trata o byte 0 do ICO como largura zero.
                if (size < 256) {
                    using (var tray = new System.Drawing.Icon(iconPath, size, size)) {
                        if (tray.Width != size || tray.Height != size)
                            throw new InvalidDataException("Wrong tray icon size: " + size + " -> " + tray.Size);
                    }
                }
            }
            foreach (var file in new[] { Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "TelecodeAI.exe"),
                                         Path.Combine(dist, Updates.Package) }) {
                using (var associated = System.Drawing.Icon.ExtractAssociatedIcon(file))
                using (var expectedIcon = new System.Drawing.Icon(iconPath, associated.Size))
                // No .NET Framework, ToBitmap sobre o ICO em memória pode interpretar PNG como DIB.
                // Compare os HICON que o Windows entrega à bandeja e ao Explorer.
                using (var native = System.Drawing.Icon.FromHandle(expectedIcon.Handle))
                using (var actualPixels = associated.ToBitmap())
                using (var expectedPixels = native.ToBitmap()) {
                    for (int x = 0; x < actualPixels.Width; x++)
                        for (int y = 0; y < actualPixels.Height; y++)
                            if (actualPixels.GetPixel(x, y).ToArgb() != expectedPixels.GetPixel(x, y).ToArgb())
                                throw new InvalidDataException("Wrong embedded icon: " + Path.GetFileName(file));
                }
            }
            Console.WriteLine("OK 10 WPF frames, tray sizes, app and installer icons");
            shell.TestNavigation();
            var markers = new [] { "🟢 ", "🟠 ", "🔴 ", "⚪ ", "" };
            var expected = new [] { "#FF009161", "#FFE07000", "#FFD22F42", "#FF708090", "#FF708090" };
            for (int i=0; i<markers.Length; i++) {
                var row = Shell.QuotaLine(markers[i] + "Estado");
                var dot = (System.Windows.Shapes.Ellipse)row.Children[0];
                var label = (System.Windows.Controls.TextBlock)row.Children[1];
                if (dot.Fill.ToString() != expected[i] || label.Text != "Estado") return 9;
            }
            Console.WriteLine("OK quota indicator colors and labels");
            foreach (string page in new [] { "Bot", "Pair", "Project", "Home", "Accounts", "Limits", "Topics", "Models", "Cycles", "Charts", "Security", "Versions" }) {
                var frame = shell.Preview(page);
                frame.Measure(new Size(834, 571));
                frame.Arrange(new Rect(0,0,834,571));
                frame.UpdateLayout();
                var logo = frame.FindName("AppLogo") as System.Windows.Controls.Image;
                if (logo == null || logo.Source != icon || !logo.SnapsToDevicePixels || !logo.UseLayoutRounding ||
                    RenderOptions.GetBitmapScalingMode(logo) != BitmapScalingMode.HighQuality)
                    throw new InvalidDataException("Unexpected sidebar logo rendering");
                var img = new RenderTargetBitmap(834,571,96,96,PixelFormats.Pbgra32);
                img.Render(frame);
                var png = new PngBitmapEncoder();
                png.Frames.Add(BitmapFrame.Create(img));
                using (var output = File.Create(Path.Combine(root, page + ".png"))) png.Save(output);
            }
            Console.WriteLine("OK WPF navigation and 12 screens");
            return 0;
        }
    }
}
