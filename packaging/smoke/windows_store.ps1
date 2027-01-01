# The Microsoft Store's version, installed the way the Store does it: it must open in a window of its own, know where
# it came from (the Store updates it, not TunesBack), and name the folder where other programs find its log.
# The Store signs the package; here, a copy gets a certificate that only this computer trusts, and only for the test.
param([Parameter(Mandatory = $true)][string]$Package)
$ErrorActionPreference = "Stop"

$copy = Join-Path ([IO.Path]::GetTempPath()) "store-test.msix"
Copy-Item $Package $copy -Force
$sdk = (Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin\10.*\x64\signtool.exe" | Sort-Object FullName | Select-Object -Last 1).FullName
$publisher = "CN=753027AD-4532-4CD9-8CA2-606C88F5A8B7"
$cert = New-SelfSignedCertificate -Type Custom -Subject $publisher -KeyUsage DigitalSignature -CertStoreLocation Cert:\CurrentUser\My `
    -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
Export-Certificate -Cert $cert -FilePath "$copy.cer" | Out-Null
Import-Certificate -FilePath "$copy.cer" -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null

$failed = $false
function Check($what, $ok) { "{0}: {1}" -f $(if ($ok) { "ok  " } else { "FAIL" }), $what; if (-not $ok) { $script:failed = $true } }
function Ask($app, $method) {
    # The window's page comes from the app itself, on a port of its own, with the key for its questions in it.
    $port = (Get-NetTCPConnection -OwningProcess $app.Id -State Listen | Select-Object -First 1).LocalPort
    $page = (Invoke-WebRequest "http://127.0.0.1:$port/" -UseBasicParsing).Content
    $token = [regex]::Match($page, 'tunesback-token"\s+content="([^"]+)"').Groups[1].Value
    Invoke-RestMethod "http://127.0.0.1:$port/api/$method" -Method Post -Body "{}" -ContentType "application/json" -Headers @{ "X-TunesBack-Token" = $token }
}
function Window($except = 0) {
    for ($i = 0; $i -lt 80; $i++) {
        $found = Get-Process tunesback -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne $except -and $_.MainWindowHandle -ne [IntPtr]::Zero } | Select-Object -First 1
        if ($found) { return $found }
        Start-Sleep -Milliseconds 500
    }
}

try {
    & $sdk sign /fd SHA256 /sha1 $cert.Thumbprint $copy | Out-Null
    if ($LASTEXITCODE) { throw "signtool ended with $LASTEXITCODE" }
    # Windows PowerShell: newer ones can't load its commands for packages.
    $family = powershell -NoProfile -Command "`$ErrorActionPreference = 'Stop'; `$ProgressPreference = 'SilentlyContinue'; Add-AppxPackage '$copy'; (Get-AppxPackage mooseses.TunesBack).PackageFamilyName"
    "installed: $family"
    Check "the family name is the one in Partner Center" ($family -eq "mooseses.TunesBack_9vg9the7geg6g")
    Start-Process "shell:AppsFolder\$family!TunesBack"
    $app = Window
    Check "it opens in its own window" ([bool]$app)
    if ($app) {
        $state = Ask $app "state"
        Check "it knows that it's from the Store" $state.from_store
        Check "it leaves updates to the Store" (-not (Ask $app "check_updates").checked)
        Check "no update check in its menu" (-not ($state.window.menu_spec.items.command -contains "check_updates"))
        Check "its log is where it says: $($state.log_dir.Replace($env:USERPROFILE, '~'))" (Test-Path (Join-Path $state.log_dir "tunesback.log"))
        $paths = (Ask $app "dev_info").paths
        Check "other programs find its database and pictures there too" ((Test-Path $paths."Library database") -and (Test-Path $paths.Thumbnails))
        Ask $app "restart" | Out-Null  # as after changing the title bar
        $again = Window $app.Id
        Check "it restarts" ([bool]$again)
        if ($again) { Check "as the Store's version" (Ask $again "state").from_store }
    }
}
finally {
    Get-Process tunesback -ErrorAction SilentlyContinue | Stop-Process -Force
    powershell -NoProfile -Command "Get-AppxPackage mooseses.TunesBack | Remove-AppxPackage"
    Get-ChildItem Cert:\LocalMachine\TrustedPeople, Cert:\CurrentUser\My | Where-Object Thumbprint -eq $cert.Thumbprint | Remove-Item
    Remove-Item $copy, "$copy.cer"
}
if ($failed) { exit 1 }
