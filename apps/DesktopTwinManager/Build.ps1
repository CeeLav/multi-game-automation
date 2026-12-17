[CmdletBinding()]
param([switch]$SideBySide)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (!(Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw '找不到 Windows 自带的 .NET Framework 64 位 C# 编译器。'
}

$outputDirectory = Join-Path $projectRoot '.tools\DesktopTwinManager'
if ($SideBySide) { $outputDirectory = Join-Path $outputDirectory 'New' }
[void][IO.Directory]::CreateDirectory($outputDirectory)
$output = Join-Path $outputDirectory 'DesktopTwinManager.exe'
$staging = Join-Path $outputDirectory ([guid]::NewGuid().ToString('N') + '.exe')
$source = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Select-Object -ExpandProperty FullName)
$options = @(
    '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/codepage:65001', '/warnaserror+',
    '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll', '/reference:Microsoft.CSharp.dll', '/reference:System.Security.dll',
    "/out:$staging"
)

try {
    & $compiler @options @source
    if ($LASTEXITCODE -ne 0) {
        throw '分身管理器编译失败。'
    }

    Move-Item -LiteralPath $staging -Destination $output -Force
    Get-Item -LiteralPath $output
}
finally {
    Remove-Item -LiteralPath $staging -ErrorAction SilentlyContinue
}
