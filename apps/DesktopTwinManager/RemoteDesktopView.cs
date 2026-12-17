using System;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace DesktopTwinManager
{
    internal sealed class RemoteDesktopView : AxHost
    {
        internal static Action<string> Trace { get; set; }

        private static void Note(string message)
        {
            Action<string> trace = Trace;
            if (trace != null) trace(message);
        }

        private const string ClientClass = "8B918B82-7985-4C24-89DF-C33AD2BBFBCD";
        private static readonly Guid ClientEventInterface = new Guid("336D5562-EFA8-482E-8CB3-C5C0FC7A7DB6");
        private const int DisconnectedEvent = 4;

        private readonly Action<int> disconnected;
        private object client;

        internal RemoteDesktopView(Action<int> disconnected) : base(ClientClass)
        {
            this.disconnected = disconnected;
            Dock = DockStyle.Fill;
            TabStop = false;
        }

        protected override void AttachInterfaces()
        {
            client = GetOcx();
        }

        protected override void CreateSink()
        {
            ComEventsHelper.Combine(client, ClientEventInterface, DisconnectedEvent, disconnected);
        }

        protected override void DetachSink()
        {
            if (client != null)
                ComEventsHelper.Remove(client, ClientEventInterface, DisconnectedEvent, disconnected);
        }

        internal void Connect()
        {
            Note("Connect start");
            // Creating the ActiveX window initializes its COM interfaces.
            if (Handle == IntPtr.Zero || client == null)
                throw new InvalidOperationException("无法创建 Windows 远程桌面控件。");

            object localChild = true;
            Note("setting ConnectToChildSession");
            ((ExtendedSettings)client).SetProperty("ConnectToChildSession", ref localChild);
            Note("SetProperty returned");

            dynamic rdp = client;
            Note("setting server/basic properties");
            rdp.Server = "localhost";
            rdp.DesktopWidth = 1920;
            rdp.DesktopHeight = 1080;
            rdp.ColorDepth = 32;
            Note("basic properties set");

            dynamic settings = rdp.AdvancedSettings7;
            Note("got AdvancedSettings7");
            settings.EnableCredSspSupport = true;
            settings.SmartSizing = true;
            settings.RedirectClipboard = false;
            settings.RedirectDrives = false;
            settings.RedirectPrinters = false;
            settings.RedirectPorts = false;
            settings.RedirectSmartCards = false;
            Note("advanced settings set");
            using (SavedCredential saved = WindowsCredentialStore.Read())
            {
                if (saved != null)
                {
                    Note("applying saved credentials");
                    rdp.UserName = saved.Account;
                    IntPtr password = Marshal.SecureStringToBSTR(saved.Password);
                    try
                    {
                        ((RdpPassword)client).SetClearTextPassword(password);
                    }
                    finally
                    {
                        Marshal.ZeroFreeBSTR(password);
                    }
                }
                Note("calling Connect");
                rdp.Connect();
                Note("Connect returned");
            }
        }

        [ComImport, Guid("C1E6743A-41C1-4A74-832A-0DD06C1C7A0E")]
        [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        private interface RdpPassword
        {
            void SetClearTextPassword(IntPtr password);
        }

        [ComImport, Guid("302D8188-0052-4807-806A-362B628F9AC5")]
        [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        private interface ExtendedSettings
        {
            void SetProperty([MarshalAs(UnmanagedType.BStr)] string name,
                [In, MarshalAs(UnmanagedType.Struct)] ref object value);
        }
    }
}
