using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;

namespace DesktopTwinManager
{
    internal static class WindowsChildSession
    {
        private const uint NoSession = uint.MaxValue;
        private const int ClientName = 10;
        private const int ConnectState = 14;
        private const int IsRemoteSession = 29;
        private const int Disconnected = 4;

        internal static bool IsParentDesktop()
        {
            using (Process current = Process.GetCurrentProcess())
            {
                if (!Environment.UserInteractive || current.SessionId == 0)
                    return false;

                uint id = (uint)current.SessionId;
                string client = Query(id, ClientName, Marshal.PtrToStringUni, "");
                bool remote = Query(id, IsRemoteSession, buffer => Marshal.ReadByte(buffer) != 0, false);
                return !remote || !string.Equals(client, Environment.MachineName, StringComparison.OrdinalIgnoreCase);
            }
        }

        internal static void RequireEnabled()
        {
            bool enabled;
            if (!WTSIsChildSessionsEnabled(out enabled))
                throw new Win32Exception();
            if (!enabled)
                throw new InvalidOperationException("Windows 尚未启用本机子会话。");
        }

        internal static uint? Read()
        {
            uint child;
            if (WTSGetChildSessionId(out child))
                return child == NoSession ? (uint?)null : child;

            const int ElementNotFound = 1168;
            int error = Marshal.GetLastWin32Error();
            if (error == ElementNotFound)
                return null;
            throw new Win32Exception(error);
        }

        internal static bool IsDisconnected(uint id)
        {
            return Query(id, ConnectState, Marshal.ReadInt32, -1) == Disconnected;
        }

        internal static void Close(uint expected)
        {
            uint? child = Read();
            if (!child.HasValue)
                return;
            if (child.Value != expected)
                throw new InvalidOperationException("子会话已变化，请刷新状态后再关闭。");

            using (Process current = Process.GetCurrentProcess())
            {
                if (expected == 0 || expected == current.SessionId)
                    throw new InvalidOperationException("无法确认要关闭的是本机子会话。");
            }

            if (WTSLogoffSession(IntPtr.Zero, expected, false))
                return;
            int error = Marshal.GetLastWin32Error();
            if (Read() == expected)
                throw new Win32Exception(error);
        }

        private static T Query<T>(uint session, int kind, Func<IntPtr, T> read, T fallback)
        {
            IntPtr buffer;
            uint length;
            if (!WTSQuerySessionInformationW(IntPtr.Zero, session, kind, out buffer, out length))
                return fallback;
            try
            {
                return length == 0 ? fallback : read(buffer);
            }
            finally
            {
                WTSFreeMemory(buffer);
            }
        }

        [DllImport("wtsapi32.dll", SetLastError = true)]
        private static extern bool WTSIsChildSessionsEnabled(out bool enabled);

        [DllImport("wtsapi32.dll", SetLastError = true)]
        private static extern bool WTSGetChildSessionId(out uint sessionId);

        [DllImport("wtsapi32.dll", SetLastError = true)]
        private static extern bool WTSLogoffSession(IntPtr server, uint sessionId, bool wait);

        [DllImport("wtsapi32.dll", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
        private static extern bool WTSQuerySessionInformationW(
            IntPtr server, uint sessionId, int kind, out IntPtr buffer, out uint length);

        [DllImport("wtsapi32.dll")]
        private static extern void WTSFreeMemory(IntPtr buffer);
    }
}
