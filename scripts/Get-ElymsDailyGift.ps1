<#
.SYNOPSIS
在异环分身里领取曳尔沐每天赠送的礼物。
.EXAMPLE
powershell.exe -NoProfile -File .\scripts\Get-ElymsDailyGift.ps1
.EXAMPLE
powershell.exe -NoProfile -File .\scripts\Get-ElymsDailyGift.ps1 -NavigateOnly
.NOTES
从已登录的简体中文客户端启动，支持大世界、角色信息页和已出现的礼物弹窗。
画面为 16:9，至少 1600×900。默认使用分身会话 2；通过 SSH 运行时，临时任务负责进入指定会话。
输出 JSON。received、reward_visible、ready 的退出码为 0，timeout 为 2，error 为 1。
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$SessionId = 2,

    [ValidateRange(5, 1800)]
    [int]$WaitSeconds = 120,

    [switch]$NavigateOnly,

    [Parameter(DontShow)]
    [string]$ResultFile
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Invoke-InDesktopSession {
    $name = 'ElymsDailyGift-' + [guid]::NewGuid().ToString('N')
    $output = Join-Path ([IO.Path]::GetTempPath()) "$name.json"
    $account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $path = '"' + $PSCommandPath + '"'
    $outputPath = '"' + $output + '"'

    $scheduler = New-Object -ComObject Schedule.Service
    $scheduler.Connect()
    $folder = $scheduler.GetFolder('\')
    $definition = $scheduler.NewTask(0)
    $definition.Principal.UserId = $account
    $definition.Principal.LogonType = 3 # InteractiveToken
    $definition.Principal.RunLevel = 1
    $definition.Settings.DisallowStartIfOnBatteries = $false
    $definition.Settings.StopIfGoingOnBatteries = $false
    $limit = if ($NavigateOnly) { 110 } else { $WaitSeconds + 110 }
    $definition.Settings.ExecutionTimeLimit = "PT$($limit)S"
    $action = $definition.Actions.Create(0)
    $action.Path = Join-Path $PSHOME 'powershell.exe'
    $action.Arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -File $path -SessionId $SessionId -WaitSeconds $WaitSeconds -ResultFile $outputPath"
    if ($NavigateOnly) { $action.Arguments += ' -NavigateOnly' }
    $action.WorkingDirectory = $PSScriptRoot

    $task = $folder.RegisterTaskDefinition($name, $definition, 2, $account, $null, 3, $null)
    $running = $null
    try {
        $running = $task.RunEx($null, 4, $SessionId, '') # TASK_RUN_USE_SESSION_ID
        $deadline = [DateTime]::UtcNow.AddSeconds($limit)
        while (!(Test-Path -LiteralPath $output) -and [DateTime]::UtcNow -lt $deadline) {
            $taskStatus = $running.State
            if ($taskStatus -eq 3 -and $task.LastTaskResult -notin @(0, 267011)) {
                if (!(Test-Path -LiteralPath $output)) {
                    throw "分身任务未能启动，计划任务返回 $($task.LastTaskResult)。"
                }
            }
            Start-Sleep -Milliseconds 350
        }
        if (!(Test-Path -LiteralPath $output)) { throw "分身会话 $SessionId 未返回结果。" }
        [IO.File]::ReadAllText($output) | ConvertFrom-Json
    } finally {
        if ($running -and !(Test-Path -LiteralPath $output)) {
            try { $running.Stop() } catch { }
        }
        $folder.DeleteTask($name, 0)
        Remove-Item -LiteralPath $output, ($output + '.tmp') -ErrorAction SilentlyContinue
    }
}

function Initialize-Capture {
    Add-Type -AssemblyName System.Drawing
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    Add-Type @'
using System;
using System.Runtime.InteropServices;

public static class ElymsWindow
{
    [StructLayout(LayoutKind.Sequential)]
    public struct Rect { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    public struct Point { public int X, Y; }

    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr window, int show);
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr window, ref Point point);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, int x, int y, int data, UIntPtr extra);
}
'@
    [void][ElymsWindow]::SetThreadDpiAwarenessContext([IntPtr]::new(-4))
    $script:asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
        $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq ('IAsyncOperation' + [char]96 + '1')
    } | Select-Object -First 1
    $language = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]::new('zh-Hans-CN')
    $script:ocr = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]::TryCreateFromLanguage($language)
    if (!$ocr) { throw 'Windows 缺少简体中文 OCR 语言支持。' }

    $games = @(Get-Process -Name HTGame -ErrorAction SilentlyContinue | Where-Object {
        $_.SessionId -eq $SessionId -and $_.MainWindowHandle -ne [IntPtr]::Zero
    })
    if ($games.Count -ne 1) { throw "请在分身会话 $SessionId 内打开异环并进入游戏。" }
    $script:gameWindow = $games[0].MainWindowHandle
    if ([ElymsWindow]::IsIconic($gameWindow)) {
        [void][ElymsWindow]::ShowWindowAsync($gameWindow, 9)
        Start-Sleep -Milliseconds 400
    }
    if ([ElymsWindow]::GetForegroundWindow() -ne $gameWindow) {
        [void][ElymsWindow]::SetForegroundWindow($gameWindow)
        Start-Sleep -Milliseconds 400
    }
    [void](Get-GameViewport)
}

function Get-GameViewport {
    $focusDeadline = [DateTime]::UtcNow.AddSeconds(2)
    while ([ElymsWindow]::GetForegroundWindow() -ne $gameWindow) {
        if ([DateTime]::UtcNow -ge $focusDeadline) { throw '异环窗口离开了分身前台。' }
        Start-Sleep -Milliseconds 120
    }
    $rect = New-Object ElymsWindow+Rect
    $origin = New-Object ElymsWindow+Point
    if (![ElymsWindow]::GetClientRect($gameWindow, [ref]$rect) -or
        ![ElymsWindow]::ClientToScreen($gameWindow, [ref]$origin)) { throw '无法读取异环窗口。' }
    if ($rect.Bottom -lt 900 -or $rect.Right * 9 -ne $rect.Bottom * 16) {
        throw "异环画面为 $($rect.Right)×$($rect.Bottom)，脚本需要至少 1600×900 的 16:9 画面。"
    }
    [pscustomobject]@{
        X = $origin.X
        Y = $origin.Y
        Scale = $rect.Right / 1920.0
    }
}

function Wait-WinRt($Operation, [Type]$ResultType) {
    $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation)).GetAwaiter().GetResult()
}

function Read-GameText([int]$X, [int]$Y, [int]$Width, [int]$Height, [int]$Scale = 3) {
    $origin = Get-GameViewport
    $X = [int]($X * $origin.Scale)
    $Y = [int]($Y * $origin.Scale)
    $Width = [int]($Width * $origin.Scale)
    $Height = [int]($Height * $origin.Scale)
    $format = [Drawing.Imaging.PixelFormat]::Format24bppRgb
    $crop = [Drawing.Bitmap]::new($Width, $Height, $format)
    $scaled = [Drawing.Bitmap]::new($Width * $Scale, $Height * $Scale, $format)
    $path = Join-Path ([IO.Path]::GetTempPath()) ('ElymsOcr-' + [guid]::NewGuid().ToString('N') + '.jpg')
    try {
        $graphics = [Drawing.Graphics]::FromImage($crop)
        try {
            $graphics.CopyFromScreen($origin.X + $X, $origin.Y + $Y, 0, 0, $crop.Size)
        } finally { $graphics.Dispose() }
        $graphics = [Drawing.Graphics]::FromImage($scaled)
        try {
            $graphics.DrawImage($crop, 0, 0, $scaled.Width, $scaled.Height)
        } finally { $graphics.Dispose() }
        $scaled.Save($path, [Drawing.Imaging.ImageFormat]::Jpeg)

        $storage = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
        $file = Wait-WinRt ($storage::GetFileFromPathAsync($path)) $storage
        $access = [Windows.Storage.FileAccessMode,Windows.Storage,ContentType=WindowsRuntime]::Read
        $streamType = [Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
        $stream = Wait-WinRt ($file.OpenAsync($access)) $streamType
        try {
            $decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
            $decoder = Wait-WinRt ($decoderType::CreateAsync($stream)) $decoderType
            $bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
            $bitmap = Wait-WinRt ($decoder.GetSoftwareBitmapAsync()) $bitmapType
            try {
                $resultType = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
                $result = Wait-WinRt ($ocr.RecognizeAsync($bitmap)) $resultType
                $result.Text -replace '\s+', ''
            } finally { $bitmap.Dispose() }
        } finally { $stream.Dispose() }
    } finally {
        $scaled.Dispose()
        $crop.Dispose()
        Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue
    }
}

function Send-GameKey([byte]$Key) {
    [void](Get-GameViewport)
    [ElymsWindow]::keybd_event($Key, 0, 0, [UIntPtr]::Zero)
    try { Start-Sleep -Milliseconds 60 }
    finally { [ElymsWindow]::keybd_event($Key, 0, 2, [UIntPtr]::Zero) }
    Start-Sleep -Milliseconds 700
}

function Send-Escape { Send-GameKey 27 }

function Move-GameCursor([int]$X, [int]$Y) {
    $origin = Get-GameViewport
    if (![ElymsWindow]::SetCursorPos($origin.X + [int]($X * $origin.Scale), $origin.Y + [int]($Y * $origin.Scale))) {
        throw '无法移动分身鼠标。'
    }
}

function Click-Game([int]$X, [int]$Y) {
    Move-GameCursor $X $Y
    [ElymsWindow]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero)
    Start-Sleep -Milliseconds 60
    [ElymsWindow]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
    Start-Sleep -Milliseconds 750
}

function Test-RewardPopup { (Read-GameText 900 449 125 42 4) -match '获得物品' }
function Test-Elyms { (Read-GameText 1280 175 235 70) -match '曳尔沐' }
function Test-CharacterInfo { (Read-GameText 1295 394 175 48 4) -match '属性' }
function Test-CharacterList { (Read-GameText 135 962 285 71) -match '等级|全部' }

function Read-GiftName {
    Click-Game 960 589
    $name = Read-GameText 890 250 310 72
    if ($name -match '好朋友贴纸|小幽灵徽章|烦恼纸飞机') { return $Matches[0] }
    throw '出现了物品奖励，但未能确认它是曳尔沐的每日礼物。'
}

function Select-Elyms {
    if (!(Test-CharacterList)) { Click-Game 1840 991 }
    if (!(Test-CharacterList)) { throw '没有识别到角色列表。' }

    # 先检查这个账号最近一次确认的格子，排序变化时再扫描列表。
    Click-Game 309 341
    if (Test-Elyms) { return }

    $previousPage = $null
    for ($page = 0; $page -lt 6; $page++) {
        $names = @()
        foreach ($y in @(147, 341, 545, 737)) {
            foreach ($x in @(126, 309, 487)) {
                Click-Game $x $y
                $name = Read-GameText 1280 175 235 70
                if ($name -match '曳尔沐') { return }
                $names += $name
            }
        }
        $pageKey = $names -join '|'
        if ($pageKey -eq $previousPage) { break }
        $previousPage = $pageKey
        Move-GameCursor 310 725
        [ElymsWindow]::mouse_event(0x0800, 0, 0, -720, [UIntPtr]::Zero)
        Start-Sleep -Milliseconds 650
    }
    throw '在角色列表里没有识别到曳尔沐。'
}

function Open-ElymsProfile {
    if (!(Test-Elyms) -and !(Test-CharacterInfo)) {
        if ((Read-GameText 1380 654 130 61) -notmatch '角色') {
            Send-GameKey 67
            $deadline = [DateTime]::UtcNow.AddSeconds(12)
            do {
                if ((Test-Elyms) -or (Test-CharacterInfo)) { break }
                Start-Sleep -Milliseconds 350
            } while ([DateTime]::UtcNow -lt $deadline)
        }
    }
    if (!(Test-Elyms) -and !(Test-CharacterInfo)) {
        if ((Read-GameText 1380 654 130 61) -notmatch '角色') { Send-Escape }
        if ((Read-GameText 1380 654 130 61) -notmatch '角色') {
            throw '没有识别到手机菜单。请从大世界或角色信息页启动。'
        }
        Click-Game 1435 614
        Start-Sleep -Milliseconds 1100
    }
    if (!(Test-Elyms)) {
        if (!(Test-CharacterInfo)) { throw '没有识别到角色信息页。' }
        Select-Elyms
    }
    if (Test-CharacterList) { Send-Escape }
    if (!(Test-Elyms) -and !(Test-RewardPopup)) { throw '没有识别到曳尔沐的角色页。' }
}

function New-GiftResult($Status, $Item, $Message) {
    [pscustomobject]@{status = $Status; item = $Item; sessionId = $SessionId; message = $Message}
}

function Invoke-ElymsGift {
    Initialize-Capture
    if (Test-RewardPopup) {
        return New-GiftResult 'reward_visible' (Read-GiftName) '已核对当前弹窗中的礼物。'
    }
    Open-ElymsProfile
    if ($NavigateOnly) { return New-GiftResult 'ready' $null '已打开曳尔沐角色页。' }

    $deadline = [DateTime]::UtcNow.AddSeconds($WaitSeconds)
    do {
        if (Test-RewardPopup) {
            return New-GiftResult 'received' (Read-GiftName) '已核对本次收到的每日礼物。'
        }
        Start-Sleep -Seconds 2
    } while ([DateTime]::UtcNow -lt $deadline)
    New-GiftResult 'timeout' $null '等待结束，未看到新的礼物奖励。'
}

try {
    if ((Get-Process -Id $PID).SessionId -eq $SessionId) {
        $lock = [Threading.Mutex]::new($false, 'Local\ElymsDailyGift')
        $locked = $false
        try {
            try { $locked = $lock.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
            if (!$locked) { throw '该分身里已有一个曳尔沐礼物任务。' }
            $result = Invoke-ElymsGift
        } finally {
            if ($locked) { $lock.ReleaseMutex() }
            $lock.Dispose()
        }
    } elseif ($ResultFile) {
        throw "无法进入分身会话 $SessionId。"
    } else {
        $result = Invoke-InDesktopSession
    }
} catch {
    $result = New-GiftResult 'error' $null $_.Exception.Message
}

$json = $result | ConvertTo-Json -Compress
if ($ResultFile) {
    [IO.File]::WriteAllText($ResultFile + '.tmp', $json, [Text.UTF8Encoding]::new($false))
    [IO.File]::Move($ResultFile + '.tmp', $ResultFile)
}
$json
switch ($result.status) {
    'timeout' { exit 2 }
    'error' { exit 1 }
    default { exit 0 }
}
