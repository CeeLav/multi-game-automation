$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (!(Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw 'Cannot find 64-bit .NET Framework csc.exe compiler.'
}

$outputDirectory = Join-Path $projectRoot '.tools\TwinRdpHost'
[void][IO.Directory]::CreateDirectory($outputDirectory)
$output = Join-Path $outputDirectory 'TwinRdpHost.exe'
$staging = Join-Path $outputDirectory ([guid]::NewGuid().ToString('N') + '.exe')

$twinMgr = Join-Path $projectRoot 'apps\DesktopTwinManager'
$sources = @(
    (Join-Path $PSScriptRoot 'Program.cs'),
    (Join-Path $twinMgr 'RemoteDesktopView.cs'),
    (Join-Path $twinMgr 'WindowsCredentialStore.cs'),
    (Join-Path $twinMgr 'WindowsChildSession.cs')
)

$options = @(
    '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/codepage:65001',
    '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
    '/reference:Microsoft.CSharp.dll', '/reference:System.Security.dll',
    "/out:$staging"
)

try {
    & $compiler @options @sources
    if ($LASTEXITCODE -ne 0) {
        throw 'TwinRdpHost compilation failed.'
    }
    Move-Item -LiteralPath $staging -Destination $output -Force
    Get-Item -LiteralPath $output | Select-Object FullName, Length
}
finally {
    Remove-Item -LiteralPath $staging -ErrorAction SilentlyContinue
}
