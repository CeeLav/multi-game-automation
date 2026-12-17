using System;
using System.Drawing;
using System.Security;
using System.Windows.Forms;

namespace DesktopTwinManager
{
    internal sealed class CredentialDialog : Form
    {
        private readonly TextBox account = new TextBox();
        private readonly TextBox password = new TextBox { UseSystemPasswordChar = true };
        private readonly Label notice = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };

        internal string ResultMessage { get; private set; }

        internal CredentialDialog()
        {
            Text = "分身登录凭据";
            StartPosition = FormStartPosition.CenterParent;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            ClientSize = new Size(495, 239);
            Font = new Font("Microsoft YaHei UI", 10);
            MaximizeBox = false;
            MinimizeBox = false;
            ShowInTaskbar = false;
            AutoScaleMode = AutoScaleMode.Dpi;

            var layout = new TableLayoutPanel
            {
                ColumnCount = 2, RowCount = 5, Dock = DockStyle.Fill, Padding = new Padding(20, 12, 20, 12)
            };
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 100));
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 41));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 45));
            Controls.Add(layout);

            AddField(layout, "Windows 账号", account, 0);
            AddField(layout, "账号密码", password, 1);

            string existing = WindowsCredentialStore.ReadAccount();
            account.Text = existing ?? WindowsCredentialStore.CurrentAccount();
            var description = new Label
            {
                Text = "凭据由 Windows 按当前用户加密，用于本机分身登录。",
                Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft
            };
            layout.Controls.Add(description, 0, 2);
            layout.SetColumnSpan(description, 2);

            layout.Controls.Add(notice, 0, 3);
            layout.SetColumnSpan(notice, 2);
            notice.ForeColor = Color.Firebrick;

            var buttons = new FlowLayoutPanel { FlowDirection = FlowDirection.RightToLeft, Dock = DockStyle.Fill };
            layout.Controls.Add(buttons, 0, 4);
            layout.SetColumnSpan(buttons, 2);
            var cancel = new Button { Text = "取消", DialogResult = DialogResult.Cancel, Width = 100, Height = 34 };
            var save = new Button { Text = "保存", Width = 100, Height = 34 };
            var remove = new Button { Text = "清除已保存", Width = 110, Height = 34, Enabled = existing != null };
            save.Click += delegate { Save(); };
            remove.Click += delegate { Remove(); };
            buttons.Controls.Add(cancel);
            buttons.Controls.Add(save);
            buttons.Controls.Add(remove);
            AcceptButton = save;
            CancelButton = cancel;
            Shown += delegate { password.Focus(); };
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            password.Clear();
            base.OnFormClosed(e);
        }

        private static void AddField(TableLayoutPanel layout, string name, TextBox input, int row)
        {
            layout.Controls.Add(new Label
            {
                Text = name, Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft
            }, 0, row);
            input.Dock = DockStyle.Fill;
            input.Margin = new Padding(3, 7, 3, 3);
            input.AccessibleName = name;
            layout.Controls.Add(input, 1, row);
        }

        private void Save()
        {
            try
            {
                using (var protectedPassword = new SecureString())
                {
                    foreach (char character in password.Text)
                        protectedPassword.AppendChar(character);
                    protectedPassword.MakeReadOnly();
                    WindowsCredentialStore.Save(account.Text, protectedPassword);
                }
                ResultMessage = "已保存分身登录凭据。";
                DialogResult = DialogResult.OK;
            }
            catch (Exception error)
            {
                notice.Text = error.Message;
            }
        }

        private void Remove()
        {
            try
            {
                WindowsCredentialStore.Remove();
                ResultMessage = "已清除分身登录凭据。";
                DialogResult = DialogResult.OK;
            }
            catch (Exception error)
            {
                notice.Text = error.Message;
            }
        }
    }
}
