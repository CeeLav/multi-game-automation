using System;
using System.Drawing;
using System.Threading;
using System.Windows.Forms;
using Timer = System.Windows.Forms.Timer;

namespace DesktopTwinManager
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            if (!WindowsChildSession.IsParentDesktop())
            {
                MessageBox.Show("请在 Windows 主桌面中打开分身管理。", "分身管理");
                return;
            }

            bool first;
            using (var instance = new Mutex(true, @"Local\MultiGameAutomation.DesktopTwinManager", out first))
            {
                if (first)
                    Application.Run(new MainForm());
                else
                    MessageBox.Show("分身管理已经打开。", "分身管理");
            }
        }
    }

    internal sealed class MainForm : Form
    {
        private enum ActionState { Idle, Opening, Closing }

        private static readonly Color Canvas = Color.FromArgb(18, 24, 35);
        private static readonly Color Slate = Color.FromArgb(25, 34, 49);
        private static readonly Color Ink = Color.FromArgb(242, 247, 254);
        private static readonly Color Muted = Color.FromArgb(164, 180, 201);
        private static readonly Color Success = Color.FromArgb(114, 223, 174);

        private readonly Button open;
        private readonly Button close;
        private readonly Button credentials;
        private readonly Label status;
        private readonly Label placeholder;
        private readonly Label feedback;
        private readonly Panel desktop;
        private readonly Timer timer;
        private RemoteDesktopView preview;
        private ActionState action;
        private DateTime deadline;
        private string message;

        internal MainForm()
        {
            Text = "分身管理";
            ClientSize = new Size(980, 660);
            MinimumSize = new Size(690, 440);
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleMode = AutoScaleMode.Dpi;
            Font = new Font("Microsoft YaHei UI", 10);
            BackColor = Canvas;
            ForeColor = Ink;

            var layout = new TableLayoutPanel
            {
                ColumnCount = 1, RowCount = 4, Dock = DockStyle.Fill,
                Padding = new Padding(26, 18, 26, 14)
            };
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 70));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 62));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 35));
            Controls.Add(layout);
            layout.Controls.Add(new Label
            {
                Text = "分身管理", Dock = DockStyle.Fill, Margin = Padding.Empty,
                Font = new Font(Font.FontFamily, 22, FontStyle.Bold),
                TextAlign = ContentAlignment.MiddleLeft
            }, 0, 0);

            var toolbar = new TableLayoutPanel { ColumnCount = 4, Dock = DockStyle.Fill, Margin = Padding.Empty };
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 124));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 124));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 124));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            layout.Controls.Add(toolbar, 0, 1);
            open = ButtonFor("开启分身", Color.FromArgb(47, 112, 220), OpenChild);
            close = ButtonFor("关闭分身", Color.FromArgb(50, 64, 85), CloseChild);
            toolbar.Controls.Add(open, 0, 0);
            toolbar.Controls.Add(close, 1, 0);
            status = new Label
            {
                Text = "正在读取会话状态", Dock = DockStyle.Fill, ForeColor = Muted,
                TextAlign = ContentAlignment.MiddleRight, Padding = new Padding(0, 0, 3, 12)
            };
            credentials = ButtonFor("账号凭据", Color.FromArgb(50, 64, 85), EditCredentials);
            toolbar.Controls.Add(credentials, 2, 0);
            toolbar.Controls.Add(status, 3, 0);

            desktop = new Panel { Dock = DockStyle.Fill, BackColor = Slate, Margin = Padding.Empty };
            layout.Controls.Add(desktop, 0, 2);
            placeholder = new Label
            {
                Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, ForeColor = Muted,
                Text = "开启分身后在这里显示子桌面"
            };
            desktop.Controls.Add(placeholder);

            feedback = new Label
            {
                Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft,
                ForeColor = Muted, AutoEllipsis = true, Margin = Padding.Empty
            };
            layout.Controls.Add(feedback, 0, 3);

            timer = new Timer { Interval = 400 };
            timer.Tick += delegate { RefreshSession(); };
            Shown += delegate { RefreshSession(); timer.Start(); };
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            timer.Dispose();
            DestroyPreview();
            base.OnFormClosed(e);
        }

        private static Button ButtonFor(string text, Color color, Action click)
        {
            var button = new Button
            {
                Dock = DockStyle.Fill, Margin = new Padding(0, 0, 10, 13), Text = text,
                ForeColor = Ink, BackColor = color, FlatStyle = FlatStyle.Flat,
                UseVisualStyleBackColor = false, Enabled = false
            };
            button.FlatAppearance.BorderSize = 0;
            button.Click += delegate { click(); };
            return button;
        }

        private void EditCredentials()
        {
            try
            {
                using (var dialog = new CredentialDialog())
                {
                    if (dialog.ShowDialog(this) != DialogResult.OK)
                        return;
                    message = dialog.ResultMessage;
                }
            }
            catch (Exception error)
            {
                message = "无法管理分身登录凭据 · " + error.Message;
            }
            RefreshSession();
        }

        private void OpenChild()
        {
            if (action != ActionState.Idle)
                return;
            try
            {
                uint? existing = WindowsChildSession.Read();
                if (existing.HasValue && !WindowsChildSession.IsDisconnected(existing.Value))
                    return;

                WindowsChildSession.RequireEnabled();
                DestroyPreview();
                message = null;
                action = ActionState.Opening;
                deadline = DateTime.UtcNow.AddSeconds(120);
                RemoteDesktopView view = null;
                view = new RemoteDesktopView(reason => OnPreviewDisconnected(view, reason));
                preview = view;
                desktop.Controls.Add(view);
                view.BringToFront();
                view.Connect();
            }
            catch (Exception error)
            {
                action = ActionState.Idle;
                message = "开启失败 · " + error.Message;
                DestroyPreview();
            }
            finally
            {
                RefreshSession();
            }
        }

        private void CloseChild()
        {
            if (action != ActionState.Idle)
                return;
            try
            {
                uint? session = WindowsChildSession.Read();
                if (!session.HasValue)
                    return;

                WindowsChildSession.Close(session.Value);
                action = ActionState.Closing;
                deadline = DateTime.UtcNow.AddSeconds(30);
                message = null;
            }
            catch (Exception error)
            {
                action = ActionState.Idle;
                message = "关闭失败 · " + error.Message;
            }
            finally
            {
                RefreshSession();
            }
        }

        private void OnPreviewDisconnected(RemoteDesktopView source, int reason)
        {
            if (IsDisposed || Disposing || !IsHandleCreated)
                return;

            BeginInvoke((MethodInvoker)delegate
            {
                if (source != preview || IsDisposed)
                    return;
                if (action == ActionState.Opening)
                {
                    action = ActionState.Idle;
                    message = "连接已断开 · Windows 错误码 " + reason;
                }
                DestroyPreview();
                RefreshSession();
            });
        }

        private void RefreshSession()
        {
            uint? session;
            bool disconnected;
            try
            {
                session = WindowsChildSession.Read();
                disconnected = session.HasValue && WindowsChildSession.IsDisconnected(session.Value);
            }
            catch (Exception error)
            {
                status.Text = "无法读取会话状态";
                status.ForeColor = Muted;
                feedback.Text = error.Message;
                open.Enabled = close.Enabled = false;
                return;
            }

            if (action == ActionState.Opening && session.HasValue && !disconnected)
                action = ActionState.Idle;
            if (action == ActionState.Closing && !session.HasValue)
            {
                action = ActionState.Idle;
                DestroyPreview();
            }
            if (action != ActionState.Idle && DateTime.UtcNow >= deadline)
            {
                message = action == ActionState.Opening ? "等待分身连接超时，可以重新开启。" : "等待分身注销超时。";
                if (action == ActionState.Opening)
                    DestroyPreview();
                action = ActionState.Idle;
            }

            status.ForeColor = Muted;
            if (action == ActionState.Opening)
                status.Text = "正在开启分身";
            else if (action == ActionState.Closing)
                status.Text = "正在关闭分身";
            else if (!session.HasValue)
                status.Text = "分身已关闭";
            else if (disconnected)
                status.Text = "分身已断开 · 会话 " + session.Value;
            else
            {
                status.Text = "分身已开启 · 会话 " + session.Value;
                status.ForeColor = Success;
            }

            placeholder.Text = session.HasValue && !disconnected
                ? "当前分身由另一个窗口连接"
                : "开启分身后在这里显示子桌面";
            open.Text = disconnected ? "连接分身" : "开启分身";
            open.Enabled = action == ActionState.Idle && (!session.HasValue || disconnected);
            close.Enabled = action == ActionState.Idle && session.HasValue;
            credentials.Enabled = action == ActionState.Idle;
            feedback.Text = message;
            if (message == null && action == ActionState.Opening)
                feedback.Text = "如 Windows 显示登录窗口，请在其中完成验证。";
            if (message == null && action == ActionState.Idle && session.HasValue)
                feedback.Text = "关闭分身会注销子会话并结束其中的程序。";
        }

        private void DestroyPreview()
        {
            if (preview == null)
                return;

            RemoteDesktopView view = preview;
            preview = null;
            view.Dispose();
        }
    }
}
