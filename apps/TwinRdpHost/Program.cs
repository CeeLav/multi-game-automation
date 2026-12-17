using System;
using System.ComponentModel;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using DesktopTwinManager;
using Timer = System.Windows.Forms.Timer;

namespace TwinRdpHost
{
    internal static class Program
    {
        private const uint DESKTOP_ALL = 0x000F01FF;

        [STAThread]
        private static int Main(string[] args)
        {
            if (args.Length == 0)
                return 2;

            string cmd = args[0].ToLowerInvariant();
            try
            {
                if (cmd == "read-account")
                {
                    Console.OutputEncoding = Encoding.UTF8;
                    string acc = WindowsCredentialStore.ReadAccount() ?? "";
                    Console.WriteLine(acc);
                    return 0;
                }
                if (cmd == "clear-credential")
                {
                    WindowsCredentialStore.Remove();
                    return 0;
                }
                if (cmd == "save-credential")
                {
                    string account = GetArg(args, "--account") ?? WindowsCredentialStore.CurrentAccount();
                    Console.InputEncoding = Encoding.UTF8;
                    string pwdRaw = Console.In.ReadToEnd().TrimEnd('\r', '\n');
                    using (var sec = new SecureString())
                    {
                        foreach (char c in pwdRaw) sec.AppendChar(c);
                        sec.MakeReadOnly();
                        WindowsCredentialStore.Save(account, sec);
                    }
                    return 0;
                }
                if (cmd == "connect")
                {
                    string stateFile = GetArg(args, "--state-file");
                    string stopFile = GetArg(args, "--stop-file");
                    return RunOnPrivateDesktop(stateFile, stopFile);
                }
                return 2;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.ToString());
                return 1;
            }
        }

        private static string GetArg(string[] args, string name)
        {
            for (int i = 0; i < args.Length - 1; i++)
            {
                if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
                    return args[i + 1];
            }
            return null;
        }

        private static int RunOnPrivateDesktop(string stateFile, string stopFile)
        {
            IntPtr hDesk = CreateDesktopW("MultiGameTwinPrivate", null, IntPtr.Zero, 0, DESKTOP_ALL, IntPtr.Zero);
            if (hDesk == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error(), "无法创建私有桌面");

            int exitCode = 0;
            Exception threadError = null;
            var worker = new Thread(() =>
            {
                try
                {
                    if (!SetThreadDesktop(hDesk))
                        throw new Win32Exception(Marshal.GetLastWin32Error(), "SetThreadDesktop 失败");

                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    Application.Run(new HiddenRdpForm(stateFile, stopFile));
                }
                catch (Exception ex)
                {
                    threadError = ex;
                    exitCode = 1;
                }
            });
            worker.SetApartmentState(ApartmentState.STA);
            worker.Start();
            worker.Join();
            CloseDesktop(hDesk);

            if (threadError != null)
            {
                WriteState(stateFile, "error", null, threadError.Message);
                Console.Error.WriteLine(threadError.ToString());
            }
            return exitCode;
        }

        internal static void WriteState(string path, string state, uint? sessionId, string message)
        {
            if (string.IsNullOrWhiteSpace(path)) return;
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                string safeMsg = (message ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", " ").Replace("\n", " ");
                string sid = sessionId.HasValue ? sessionId.Value.ToString() : "null";
                string json = "{\"state\":\"" + state + "\",\"session_id\":" + sid + ",\"pid\":" +
                              System.Diagnostics.Process.GetCurrentProcess().Id +
                              ",\"message\":\"" + safeMsg + "\",\"ts\":\"" +
                              DateTime.Now.ToString("yyyy-MM-ddTHH:mm:ss") + "\"}";
                string tmp = path + ".tmp";
                File.WriteAllText(tmp, json, new UTF8Encoding(false));
                if (File.Exists(path)) File.Delete(path);
                File.Move(tmp, path);
            }
            catch { }
        }

        [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateDesktopW(
            string lpszDesktop, string lpszDevice, IntPtr pDevmode, uint dwFlags, uint dwDesiredAccess, IntPtr lpsa);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool SetThreadDesktop(IntPtr hDesktop);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool CloseDesktop(IntPtr hDesktop);
    }

    internal sealed class HiddenRdpForm : Form
    {
        private readonly string stateFile;
        private readonly string stopFile;
        private readonly Timer timer;
        private RemoteDesktopView view;
        private bool connectedReported;

        internal HiddenRdpForm(string stateFile, string stopFile)
        {
            this.stateFile = stateFile;
            this.stopFile = stopFile;
            Text = "TwinRdpHostPrivate";
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            Bounds = new Rectangle(0, 0, 1920, 1080);

            timer = new Timer { Interval = 350 };
            timer.Tick += OnTick;
            Shown += OnShown;
        }

        private void OnShown(object sender, EventArgs e)
        {
            try
            {
                WindowsChildSession.RequireEnabled();
                Program.WriteState(stateFile, "connecting", WindowsChildSession.Read(), "正在私有桌面连接本机子会话...");
                view = new RemoteDesktopView(OnDisconnected);
                Controls.Add(view);
                view.Connect();
                timer.Start();
            }
            catch (Exception ex)
            {
                Program.WriteState(stateFile, "error", WindowsChildSession.Read(), ex.Message);
                Close();
            }
        }

        private void OnTick(object sender, EventArgs e)
        {
            try
            {
                if (!string.IsNullOrWhiteSpace(stopFile) && File.Exists(stopFile))
                {
                    timer.Stop();
                    Program.WriteState(stateFile, "disconnecting", WindowsChildSession.Read(), "收到断连指令");
                    try { if (view != null) view.Dispose(); } catch { }
                    view = null;
                    Program.WriteState(stateFile, "disconnected", WindowsChildSession.Read(), "已断连分身");
                    Close();
                    return;
                }

                uint? sid = WindowsChildSession.Read();
                if (!connectedReported && sid.HasValue && !WindowsChildSession.IsDisconnected(sid.Value))
                {
                    connectedReported = true;
                    Program.WriteState(stateFile, "connected", sid, "子会话已连接");
                }
            }
            catch { }
        }

        private void OnDisconnected(int reason)
        {
            if (IsDisposed || Disposing || !IsHandleCreated) return;
            BeginInvoke((MethodInvoker)delegate
            {
                timer.Stop();
                Program.WriteState(stateFile, "disconnected", WindowsChildSession.Read(), "RDP 已断开，原因码 " + reason);
                Close();
            });
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            timer.Dispose();
            try { if (view != null) view.Dispose(); } catch { }
            base.OnFormClosed(e);
        }
    }
}
