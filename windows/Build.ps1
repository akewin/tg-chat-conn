[CmdletBinding()]
param(
    [ValidatePattern('^\d{1,4}\.\d{1,4}\.\d{1,4}$')][string]$Version = '1.28.1',
    [ValidatePattern('^[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+$')][string]$Repository = 'akewin/tg-chat-conn',
    [switch]$NewPublisher,
    [switch]$TestUI,
    [switch]$Test
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if ($Repository.EndsWith('/..') -or $Repository.EndsWith('/.')) { throw 'Invalid repository.' }
$root = (Get-Location).Path
$tools = Join-Path $root 'build\tools'
$out = Join-Path $root "dist\$Version"
$tmp = Join-Path $root ('build\' + [guid]::NewGuid().ToString('N'))
$stage = Join-Path $tmp 'app'
$python = Join-Path $root '.venv\Scripts\python.exe'
$fx = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319'
$csc = Join-Path $fx 'csc.exe'
function Confirm-CommandResult {
    if ($LASTEXITCODE -ne 0) { throw "Tool exited with $LASTEXITCODE." }
}
function Get-VerifiedTool([string]$Name,[string]$Url,[string]$Hash) {
    $path = Join-Path $tools $Name
    if (!(Test-Path -LiteralPath $path)) { Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $path }
    if ((Get-FileHash -LiteralPath $path).Hash -ne $Hash) { throw "Invalid hash for $Name" }
}
New-Item -ItemType Directory -Path $tools,$tmp,$out -Force | Out-Null
Get-VerifiedTool 'python.zip' 'https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip' '90905E64A840557D8C1BC4F5B74DB3D7EE85E3FFB217611CAC1C7813ACEA4159'
Get-VerifiedTool 'inno.zip' 'https://api.nuget.org/v3-flatcontainer/tools.innosetup/6.7.3/tools.innosetup.6.7.3.nupkg' 'F780898E402FF80612CC8D9FCB8C6E02932BD1CB4C900FFDAA31F9341CFB49F4'
Expand-Archive -LiteralPath "$tools\inno.zip" -DestinationPath "$tmp\compiler"
$iscc = "$tmp\compiler\tools\ISCC.exe"
if ((Get-AuthenticodeSignature $iscc).Status -ne 'Valid') { throw 'Invalid ISCC signature.' }
& $python -B windows\package.py $stage
Confirm-CommandResult
$oldMode = $env:TELECODEAI_INSTALLED
$env:TELECODEAI_INSTALLED = '1'
$old = $env:LOCALAPPDATA
try {
    $env:LOCALAPPDATA = "$tmp\probe"
    $result = '{"action":"smoke"}' | & "$stage\runtime\python.exe" -I -B -X utf8 "$stage\bridge.py"
    Confirm-CommandResult
    if ($Test -or $TestUI) {
        & "$stage\runtime\python.exe" -I -B -X utf8 "$root\tests\chart_demo.py" $tmp
        Confirm-CommandResult
    }
    if ($result -ne 'TC|SMOKE') { throw 'Embedded bot failed.' }
} finally {
    $env:LOCALAPPDATA = $old
    $env:TELECODEAI_INSTALLED = $oldMode
}

$common = @('/nologo','/codepage:65001','/optimize+','/platform:x64','/r:System.Security.dll','/r:System.Web.Extensions.dll','/r:System.Net.Http.dll')
& $csc @common /define:PUBLISH "/out:$tmp\Publisher.exe" windows\Release.cs
Confirm-CommandResult
$mode = if ($NewPublisher) {'create'} else {'public'}
& "$tmp\Publisher.exe" $mode "$tmp\publisher.xml"
Confirm-CommandResult
[IO.File]::WriteAllText("$tmp\repo.txt", $Repository)
[IO.File]::WriteAllText("$tmp\version.cs", ('[assembly:System.Reflection.AssemblyVersion("' + $Version + '.0")]'))
Add-Type -AssemblyName System.Drawing
$source = [Drawing.Image]::FromFile("$PSScriptRoot\TelecodeAI.png")
$small = [Drawing.Image]::FromFile("$PSScriptRoot\TelecodeAI-small.png")
$sizes = @(16,20,24,32,40,48,64,96,128,256)
$writer = [IO.BinaryWriter]::new([IO.File]::Create("$stage\TelecodeAI.ico"))
try {
    if ($source.Width -ne $source.Height -or $small.Width -ne $small.Height) { throw 'Expected square icons.' }
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]$sizes.Count)
    $offset = 6 + 16 * $sizes.Count
    $frames = foreach ($size in $sizes) {
        $bitmap = [Drawing.Bitmap]::new($size, $size)
        $graphics = [Drawing.Graphics]::FromImage($bitmap)
        $frame = [IO.MemoryStream]::new()
        try {
            $graphics.InterpolationMode = 'HighQualityBicubic'
            $graphics.PixelOffsetMode = 'Half'
            # Reforcar o terminal nas escalas pequenas da bandeja.
            $art = if ($size -le 24) { $small } else { $source }
            $graphics.DrawImage($art, 0, 0, $size, $size)
            $bitmap.Save($frame, [Drawing.Imaging.ImageFormat]::Png)
            $writer.Write([byte]($size % 256))
            $writer.Write([byte]($size % 256))
            $writer.Write([uint16]0)
            $writer.Write([uint16]1)
            $writer.Write([uint16]32)
            $writer.Write([int]$frame.Length)
            $writer.Write([int]$offset)
            $offset += $frame.Length
            ,$frame.ToArray()
        } finally { $frame.Dispose(); $graphics.Dispose(); $bitmap.Dispose() }
    }
    foreach ($frame in $frames) { $writer.Write([byte[]]$frame) }
} finally { $writer.Dispose(); $small.Dispose(); $source.Dispose() }
$refs = @("/r:$fx\WPF\PresentationCore.dll","/r:$fx\WPF\PresentationFramework.dll","/r:$fx\WPF\WindowsBase.dll",
    '/r:System.Xaml.dll','/r:System.Windows.Forms.dll','/r:System.Drawing.dll',"/win32icon:$stage\TelecodeAI.ico",
    '/resource:CHANGELOG.md,changes','/resource:windows\Main.xaml,screen',"/resource:$tmp\publisher.xml,publisher","/resource:$tmp\repo.txt,repository",
    "$tmp\version.cs",'windows\Runtime.cs','windows\Release.cs','windows\App.cs','windows\Security.cs','windows\Admin.cs')
& $csc @common /target:winexe "/out:$stage\TelecodeAI.exe" @refs
Confirm-CommandResult
& $iscc /Qp "/DProductVersion=$Version" "/DInput=$stage" "/DOutput=$out" windows\Setup.iss
Confirm-CommandResult
& "$tmp\Publisher.exe" sign $Repository $Version "$out\TelecodeAI-Setup.exe" "$out\TelecodeAI-Update.json"
Confirm-CommandResult
if ($Test -or $TestUI) {
    & $csc @common /define:TEST /main:Telecode.Tests "/out:$stage\Tests.exe" @refs windows\Tests.cs
    Confirm-CommandResult
    & "$stage\Tests.exe" $out $tmp
    Confirm-CommandResult
}
if ($Test) {
    & "$PSScriptRoot\Test-Installer.ps1" -Release $out -Workspace $tmp
}
Write-Output "Build: $tmp"
Get-FileHash -LiteralPath "$out\TelecodeAI-Setup.exe"
