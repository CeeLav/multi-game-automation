using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.Cryptography;
using System.Text;

namespace DesktopTwinManager
{
    internal sealed class SavedCredential : IDisposable
    {
        internal SavedCredential(string account, SecureString password)
        {
            Account = account;
            Password = password;
        }

        internal string Account { get; private set; }
        internal SecureString Password { get; private set; }

        public void Dispose()
        {
            Password.Dispose();
        }
    }

    internal static class WindowsCredentialStore
    {
        private const int AccountLengthBytes = sizeof(int);
        private const uint ReplaceExisting = 0x1;
        private const uint WriteThrough = 0x8;
        private static readonly byte[] Purpose = Encoding.UTF8.GetBytes("MultiGameAutomation/DesktopTwinManager/localhost/v1");

        internal static void Save(string name, SecureString password, string path = null)
        {
            if (string.IsNullOrWhiteSpace(name) || password == null || password.Length == 0)
                throw new ArgumentException("请填写 Windows 账号和密码。");

            byte[] account = Encoding.Unicode.GetBytes(name.Trim());
            int passwordSize = checked(password.Length * sizeof(char));
            var data = new byte[AccountLengthBytes + account.Length + passwordSize];
            IntPtr passwordBuffer = IntPtr.Zero;
            try
            {
                Buffer.BlockCopy(BitConverter.GetBytes(account.Length), 0, data, 0, AccountLengthBytes);
                Buffer.BlockCopy(account, 0, data, AccountLengthBytes, account.Length);
                passwordBuffer = Marshal.SecureStringToCoTaskMemUnicode(password);
                Marshal.Copy(passwordBuffer, data, AccountLengthBytes + account.Length, passwordSize);

                byte[] encrypted = ProtectedData.Protect(data, Purpose, DataProtectionScope.CurrentUser);
                WriteAtomically(path ?? CredentialPath(), encrypted);
            }
            finally
            {
                if (passwordBuffer != IntPtr.Zero)
                    Marshal.ZeroFreeCoTaskMemUnicode(passwordBuffer);
                Array.Clear(data, 0, data.Length);
            }
        }

        internal static SavedCredential Read(string path = null)
        {
            return WithCredential(path ?? CredentialPath(), (account, data, passwordOffset) =>
            {
                var password = new SecureString();
                try
                {
                    for (int offset = passwordOffset; offset < data.Length; offset += sizeof(char))
                        password.AppendChar((char)BitConverter.ToUInt16(data, offset));
                    password.MakeReadOnly();
                    return new SavedCredential(account, password);
                }
                catch
                {
                    password.Dispose();
                    throw;
                }
            });
        }

        internal static string ReadAccount()
        {
            return WithCredential(CredentialPath(), (account, data, offset) => account);
        }

        internal static void Remove(string path = null)
        {
            try
            {
                File.Delete(path ?? CredentialPath());
            }
            catch (DirectoryNotFoundException) { }
        }

        internal static string CurrentAccount()
        {
            IntPtr pointer;
            if (NetUserGetInfo(null, Environment.UserName, 24, out pointer) == 0)
            {
                try
                {
                    var identity = (InternetIdentity)Marshal.PtrToStructure(pointer, typeof(InternetIdentity));
                    if (identity.IsInternetIdentity && !string.IsNullOrWhiteSpace(identity.Provider) &&
                        !string.IsNullOrWhiteSpace(identity.Principal))
                        return identity.Provider + "\\" + identity.Principal;
                }
                finally
                {
                    NetApiBufferFree(pointer);
                }
            }

            return Environment.UserDomainName + "\\" + Environment.UserName;
        }

        private static string CredentialPath()
        {
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "MultiGameAutomation", "DesktopTwinManager", "credential.dat");
        }

        private static T WithCredential<T>(string path, Func<string, byte[], int, T> use) where T : class
        {
            byte[] encrypted;
            try
            {
                encrypted = File.ReadAllBytes(path);
            }
            catch (FileNotFoundException) { return null; }
            catch (DirectoryNotFoundException) { return null; }

            byte[] data = ProtectedData.Unprotect(encrypted, Purpose, DataProtectionScope.CurrentUser);
            try
            {
                if (data.Length < AccountLengthBytes + 2 * sizeof(char) || data.Length % sizeof(char) != 0)
                    throw new InvalidDataException("已保存的登录凭据不完整。");

                int length = BitConverter.ToInt32(data, 0);
                if (length <= 0 || length % sizeof(char) != 0 || length > data.Length - AccountLengthBytes - sizeof(char))
                    throw new InvalidDataException("已保存的账号不完整。");
                string account = Encoding.Unicode.GetString(data, AccountLengthBytes, length);
                return use(account, data, AccountLengthBytes + length);
            }
            finally
            {
                Array.Clear(data, 0, data.Length);
            }
        }

        private static void WriteAtomically(string path, byte[] encrypted)
        {
            string directory = Path.GetDirectoryName(path);
            Directory.CreateDirectory(directory);
            string staging = Path.Combine(directory, Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                File.WriteAllBytes(staging, encrypted);
                if (!MoveFileExW(staging, path, ReplaceExisting | WriteThrough))
                    throw new Win32Exception();
            }
            finally
            {
                File.Delete(staging);
            }
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct InternetIdentity
        {
            [MarshalAs(UnmanagedType.Bool)]
            internal bool IsInternetIdentity;
            internal uint Flags;
            internal string Provider;
            internal string Principal;
            internal IntPtr Sid;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
        private static extern bool MoveFileExW(string existing, string replacement, uint flags);

        [DllImport("netapi32.dll", CharSet = CharSet.Unicode)]
        private static extern uint NetUserGetInfo(string server, string username, uint level, out IntPtr buffer);

        [DllImport("netapi32.dll")]
        private static extern uint NetApiBufferFree(IntPtr buffer);
    }
}
