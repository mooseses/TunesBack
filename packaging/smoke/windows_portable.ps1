# The portable version as people get it: Windows marks every file that Explorer unzips from a download as
# coming from the internet, and .NET loads no such library unless the app says that it may. Without .NET there's
# no window, and TunesBack opens in the browser. Fails if that happens.
param([Parameter(Mandatory = $true)][string]$Exe)
$ErrorActionPreference = "Stop"

$app = Join-Path ([IO.Path]::GetTempPath()) "tunesback-downloaded"
Copy-Item (Split-Path (Resolve-Path $Exe)) $app -Recurse
Get-ChildItem $app -Recurse -File | ForEach-Object {
    Set-Content -LiteralPath $_.FullName -Stream Zone.Identifier -Value "[ZoneTransfer]`r`nZoneId=3"
}

# Started directly: a double click would first ask whether to run a file from the internet.
$start = [Diagnostics.ProcessStartInfo]::new((Join-Path $app (Split-Path $Exe -Leaf)))
$start.UseShellExecute = $false
$proc = [Diagnostics.Process]::Start($start)
for ($i = 0; $i -lt 60 -and -not $proc.HasExited -and $proc.MainWindowHandle -eq [IntPtr]::Zero; $i++) {
    Start-Sleep -Milliseconds 500; $proc.Refresh()
}
$opened = -not $proc.HasExited -and $proc.MainWindowHandle -ne [IntPtr]::Zero
if (-not $proc.HasExited) { $proc.Kill() }
if ($opened) { "A downloaded copy opens in its own window"; exit 0 }
"FAIL: a downloaded copy opens no window"
Get-Content (Join-Path $env:LOCALAPPDATA "TunesBack\Logs\tunesback.log") -Tail 60 -ErrorAction SilentlyContinue
exit 1
