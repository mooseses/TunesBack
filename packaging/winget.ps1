# Makes the winget manifests for this version of TunesBack from the ones of the version before, and with
# -Submit opens the pull request at microsoft/winget-pkgs (WINGET_CREATE_GITHUB_TOKEN has the token).
param([switch]$Submit)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

$version = python -m tunesback.version | Where-Object { $_ -match "^pep440=" } | ForEach-Object { $_.Split("=")[1] }
$release = "https://github.com/mooseses/TunesBack/releases"
Invoke-WebRequest https://aka.ms/wingetcreate/latest -OutFile wingetcreate.exe
./wingetcreate.exe update mooseses.TunesBack --version $version --out winget `
  --urls "$release/download/v$version/TunesBack-Windows-v$version-x64.exe" `
  --release-notes-url "$release/tag/v$version" --release-date (Get-Date -Format yyyy-MM-dd)
$installer = Get-ChildItem winget -Recurse -Filter *.installer.yaml | Select-Object -First 1
# The name in Windows' list of apps has the version in it, which the tool leaves as it was.
(Get-Content $installer -Raw) -replace "TunesBack version [\d.]+", "TunesBack version $version" | Set-Content $installer -NoNewline
Get-Content $installer
if ($Submit) {
  ./wingetcreate.exe submit --no-open --prtitle "New version: mooseses.TunesBack version $version" $installer.DirectoryName
}
