# 分身管理

在 Windows 主桌面开启或关闭当前账号的本机子会话。开启后应用会显示子桌面。关闭分身会注销子会话并结束其中的程序。关闭应用窗口会中断预览连接，子会话仍可重新连接或注销。

## 构建和运行

在项目根目录执行以下命令。

~~~powershell
powershell.exe -NoProfile -File .\apps\DesktopTwinManager\Build.ps1
~~~

在资源管理器里打开 **.tools\DesktopTwinManager\DesktopTwinManager.exe** 即可运行。构建依赖 Windows 自带的 .NET Framework 64 位 C# 编译器。运行依赖系统的远程桌面 ActiveX 控件和已启用的 [Windows 子会话功能](https://learn.microsoft.com/windows/win32/termserv/child-sessions)。Windows 如显示登录提示，可以直接在系统窗口完成登录。

## 账号凭据

在管理器中选择「账号凭据」，可以保存、替换或清除本机分身的 Windows 登录凭据。管理器按当前 Windows 账户类型给出默认账号。凭据使用 Windows DPAPI 当前用户加密，开启分身时用于本机连接。清除保存项后，Windows 会按当前登录状态决定是否显示登录提示。

旧版本正在运行时，可以用以下命令单独构建新版。

~~~powershell
powershell.exe -NoProfile -File .\apps\DesktopTwinManager\Build.ps1 -SideBySide
~~~

新版位于 **.tools\DesktopTwinManager\New\DesktopTwinManager.exe**。
