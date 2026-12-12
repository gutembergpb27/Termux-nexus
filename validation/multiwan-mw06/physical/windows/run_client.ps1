# MW06 - Windows side of the physical pilot (LAB ONLY). Windows PowerShell 5.1 compatible, ASCII only.
# Asks for the phone's Tailscale IP (never stored), lets the Python client ask for the HMAC secret at a HIDDEN prompt
# (never stored), runs phases P0..P6 and packs the evidence directory as a zip + .sha256 for transfer to Termux.
# This script never changes the Windows network, firewall or antivirus.
param(
    [int]$Port = 47006,
    [int]$K = 10,
    [double]$CutSeconds = 30,
    [double]$PreCut = 15,
    [double]$PostCut = 30,
    [ValidateSet("airplane", "starlink-wan", "wifi-off", "other")][string]$CutMethod = "airplane",
    [ValidateSet("base-first", "adap-first")][string]$P4Order = "base-first",
    [int]$ProbeCount = 30,
    [int]$ActivePings = 5,
    [int]$CrashTasks = 6,
    [int]$CrashMatrixN = 150,
    [string]$Extra = ""   # e.g. -Extra "--skip-p0 --probe-interval 0.5" (one string: arrays do not survive -File)
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Client = Join-Path $Root "tools\mw06_physical_client.py"
if (-not (Test-Path $Client)) { throw "package incomplete: tools\mw06_physical_client.py not found" }

if ($env:MW05E_SECRET) {
    Remove-Item Env:MW05E_SECRET
    Write-Host "MW05E_SECRET was set in this session and has been REMOVED; the secret is typed at the hidden prompt."
}

$ip = (Read-Host "Tailscale IP of the Motorola (100.x.y.z, see the Tailscale app on the phone)").Trim()
$addr = $null
if (-not [System.Net.IPAddress]::TryParse($ip, [ref]$addr)) { throw "not a literal IP address" }
$ok = $false
if ($addr.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork) {
    $b = $addr.GetAddressBytes()
    $ok = ($b[0] -eq 100) -and ($b[1] -ge 64) -and ($b[1] -le 127)   # 100.64.0.0/10 (Tailscale CGNAT range)
} else {
    $b = $addr.GetAddressBytes()
    $ok = ($b[0] -eq 0xfd) -and ($b[1] -eq 0x7a) -and ($b[2] -eq 0x11) -and ($b[3] -eq 0x5c) -and ($b[4] -eq 0xa1) -and ($b[5] -eq 0xe0)
}
if (-not $ok) { throw "refused: not a Tailscale address (100.64.0.0/10 or fd7a:115c:a1e0::/48)" }

Write-Host ""
Write-Host "This run sends authenticated tasks to the phone over Tailscale and, in P4, asks YOU to cut the PHONE link"
Write-Host "twice for $CutSeconds s ($CutMethod). The Windows fiber is never touched."
$conf = Read-Host "Type AUTORIZO to authorize this remote run"
if ($conf -ne "AUTORIZO") { throw "not authorized" }

$utc = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$EvRoot = Join-Path $Root "evidence"
New-Item -ItemType Directory -Force $EvRoot | Out-Null
$Out = Join-Path $EvRoot "physical-$utc"
$argsList = @("-I", "-B", $Client, "--host", $ip, "--port", "$Port", "--out", $Out, "--authorized-remote-run",
    "--k", "$K", "--cut-seconds", "$CutSeconds", "--pre-cut", "$PreCut", "--post-cut", "$PostCut",
    "--cut-method", $CutMethod, "--p4-order", $P4Order, "--probe-count", "$ProbeCount",
    "--active-pings", "$ActivePings", "--crash-tasks", "$CrashTasks", "--crash-matrix-n", "$CrashMatrixN")
if ($Extra.Trim()) { $argsList += ($Extra.Trim() -split "\s+") }
& python @argsList
$rc = $LASTEXITCODE
$ip = $null; $addr = $null
Write-Host "client exit code: $rc"
if ($rc -eq 3) { throw "authentication preflight failed: compare fingerprints, check the server and the IP; nothing was executed" }
if (-not (Test-Path (Join-Path $Out "SHA256SUMS"))) { throw "no SHA256SUMS in the output: run incomplete" }

# pack for transfer to Termux (zip + sha256sum-compatible line, LF, ASCII)
$zipName = "mw06-client-evidence-$utc.zip"
$zip = Join-Path $EvRoot $zipName
# Python zipfile (forward-slash entry names; PS 5.1 Compress-Archive writes backslashes that break on Linux)
& python -I -B (Join-Path $PSScriptRoot "zip_evidence.py") $Out $zip
if ($LASTEXITCODE -ne 0) { throw "zip failed" }
$h = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
[System.IO.File]::WriteAllText("$zip.sha256", "$h  $zipName`n", [System.Text.Encoding]::ASCII)
Write-Host ""
Write-Host "Evidence dir : evidence\physical-$utc"
Write-Host "Transfer     : evidence\$zipName  +  evidence\$zipName.sha256  (to Termux, for run_verify.sh)"
Write-Host "SHA256       : $h"
