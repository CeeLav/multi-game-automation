[CmdletBinding()]
param(
    [ValidateSet('Start', 'Stop', 'Restart', 'Status')]
    [string]$Action = 'Start'
)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$serverScript = Join-Path $projectRoot 'backend\run_server.py'
$port = 18765
$taskName = 'MGA_WebPlatform'
$fwName = 'MultiGameAutomation-Web-18765'

$pyCmd = (Get-Command python -ErrorAction Stop).Source
$pythonw = Join-Path (Split-Path $pyCmd -Parent) 'pythonw.exe'
if (!(Test-Path -LiteralPath $pythonw)) { $pythonw = $pyCmd }

function Stop-Platform {
    $procs = Get-CimInstance Win32_Process -Filter "CommandLine LIKE '%run_server.py%'" -ErrorAction SilentlyContinue
    foreach ($p in $procs) {
        try { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue } catch {}
    }
    Start-Sleep -Milliseconds 600
}

function Ensure-Firewall {
    $existing = Get-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue
    if ($existing) { Remove-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue }
    New-NetFirewallRule -DisplayName $fwName `
        -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port `
        -RemoteAddress @('127.0.0.1', '100.64.0.0/10', '192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12') `
        -Profile Any | Out-Null
}

function Register-And-Start {
    Ensure-Firewall
    $svc = New-Object -ComObject Schedule.Service
    $svc.Connect()
    $root = $svc.GetFolder('\')

    $td = $svc.NewTask(0)
    $td.RegistrationInfo.Description = 'Multi-Game Automation Web Platform (port 18765)'
    $sid = ([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value)
    $td.Principal.UserId = $sid
    $td.Principal.LogonType = 3
    $td.Principal.RunLevel = 1
    $td.Settings.Enabled = $true
    $td.Settings.AllowDemandStart = $true
    $td.Settings.DisallowStartIfOnBatteries = $false
    $td.Settings.StopIfGoingOnBatteries = $false
    $td.Settings.ExecutionTimeLimit = 'PT0S'
    $td.Settings.Hidden = $true

    $trigger = $td.Triggers.Create(9) # TASK_TRIGGER_LOGON
    $trigger.UserId = $sid
    $trigger.Enabled = $true

    $act = $td.Actions.Create(0)
    $act.Path = $pythonw
    $act.Arguments = "-B `"$serverScript`""
    $act.WorkingDirectory = (Join-Path $projectRoot 'backend')

    $reg = $root.RegisterTaskDefinition($taskName, $td, 6, $null, $null, 3)
    $reg.Run($null) | Out-Null

    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/v1/health" -TimeoutSec 2
            if ($resp.ok) {
                Write-Output "SERVER_ONLINE port=$port active_run=$($resp.active_run_id) twin=$($resp.twin.state):$($resp.twin.session_id)"
                return
            }
        } catch {}
        Start-Sleep -Milliseconds 500
    }
    throw "Server did not respond on port $port within 20s."
}

switch ($Action) {
    'Stop' { Stop-Platform; Write-Output 'STOPPED' }
    'Start' { Stop-Platform; Register-And-Start }
    'Restart' { Stop-Platform; Register-And-Start }
    'Status' {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/v1/health" -TimeoutSec 3
        $resp | ConvertTo-Json -Depth 4
    }
}
