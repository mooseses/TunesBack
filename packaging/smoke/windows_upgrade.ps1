# The installer, the way most people on Windows come to it: over TunesBack 1.2.0, which was built with another
# toolkit and left other files there. Fails if the new version doesn't open its window, or if old files stay.
param([Parameter(Mandatory = $true)][string]$Installer)
$ErrorActionPreference = "Stop"
$app = Join-Path $env:ProgramFiles "TunesBack"
$temp = [IO.Path]::GetTempPath()

function Install($setup) {
    $run = Start-Process $setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -PassThru -Wait
    if ($run.ExitCode -ne 0) { "FAIL: $setup ended with $($run.ExitCode)"; exit 1 }
}

$old = Join-Path $temp "tunesback-1.2.0.exe"
Invoke-WebRequest "https://github.com/mooseses/TunesBack/releases/download/1.2.0/TunesBack-Windows-v1.2.0-x64.exe" -OutFile $old
Install $old
"1.2.0 installed: $((Get-ChildItem $app -Recurse -File).Count) files"
Install (Resolve-Path $Installer).Path

# What the installer should leave: the new version and its own uninstaller.
$stray = Get-ChildItem $app | Where-Object { $_.Name -notin "_internal", "tunesback.exe", "tunesback.exe.config" -and $_.Name -notlike "unins*" }
$proc = Start-Process (Join-Path $app "tunesback.exe") -PassThru
for ($i = 0; $i -lt 60 -and -not $proc.HasExited -and $proc.MainWindowHandle -eq [IntPtr]::Zero; $i++) {
    Start-Sleep -Milliseconds 500; $proc.Refresh()
}
$opened = -not $proc.HasExited -and $proc.MainWindowHandle -ne [IntPtr]::Zero
if (-not $proc.HasExited) { $proc.Kill() }
if (-not $opened) {
    "FAIL: installed over 1.2.0, no window opens"
    Get-Content (Join-Path $env:LOCALAPPDATA "TunesBack\Logs\tunesback.log") -Tail 40 -ErrorAction SilentlyContinue
} else { "Installed over 1.2.0, it opens in its own window" }
if ($stray) { "FAIL: 1.2.0 left these behind:"; $stray | ForEach-Object { "  $($_.Name)$(if ($_.PSIsContainer) { '\' })" } }
if (-not $opened -or $stray) { exit 1 }
