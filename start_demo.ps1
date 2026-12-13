<#
Start the demo with one command:
  1. open a Cloudflare quick tunnel and wait for its https address,
  2. start the app with that address as the phone address (PUBLIC_URL), so the Join QR is right at once,
  3. open the lecturer dashboard in the browser.

  .\start_demo.ps1            # normal start
  .\start_demo.ps1 -Fresh     # start with an empty database (the old one is kept as a .bak copy)
  .\start_demo.ps1 -Port 5050

Stop with Ctrl+C: it stops the app and the tunnel.
#>
param(
    [int]$Port = 5000,
    [switch]$Fresh,
    [int]$TunnelTimeoutSec = 45
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Write-Step($text) { Write-Host "`n>> $text" -ForegroundColor Cyan }

# ---- checks ---------------------------------------------------------------
if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
    Write-Host "cloudflared is not installed. Install it with:  winget install Cloudflare.cloudflared" -ForegroundColor Red
    exit 1
}
if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    Write-Host "Python launcher 'py' was not found. Install Python 3 first." -ForegroundColor Red
    exit 1
}
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    Write-Host "Port $Port is already in use (maybe the app is already running in another window). Close it, or use -Port." -ForegroundColor Red
    exit 1
}

if ($Fresh -and (Test-Path "teaching_tool.db")) {
    $backup = "teaching_tool.{0}.bak" -f (Get-Date -Format "yyyyMMdd-HHmmss")
    Move-Item "teaching_tool.db" $backup
    Write-Step "Fresh start: the old database was kept as $backup"
}

# ---- 1. tunnel ------------------------------------------------------------
Write-Step "Opening the Cloudflare tunnel..."
$log = Join-Path $env:TEMP ("cloudflared-demo-{0}.log" -f $PID)
$tunnel = Start-Process cloudflared -ArgumentList "tunnel --url http://localhost:$Port" `
    -RedirectStandardError $log -RedirectStandardOutput "$log.out" -WindowStyle Hidden -PassThru

$url = $null
$deadline = (Get-Date).AddSeconds($TunnelTimeoutSec)
while (-not $url -and (Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 500
    if ($tunnel.HasExited) { break }
    if (Test-Path $log) {
        $m = Select-String -Path $log -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
        if ($m) { $url = $m.Matches[0].Value }
    }
}
if (-not $url) {
    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force }
    Write-Host "No tunnel address after $TunnelTimeoutSec s. Check the internet connection (or switch to the phone hotspot) and run again." -ForegroundColor Red
    Write-Host "cloudflared log: $log"
    exit 1
}
Write-Host "   Tunnel: $url" -ForegroundColor Green

# The address works only once cloudflared has registered a connection. Looking it up earlier fails,
# and a failed lookup can be cached by the network for minutes, so wait for the registration first.
$registered = $false
while (-not $registered -and (Get-Date) -lt $deadline.AddSeconds(15)) {
    if (Select-String -Path $log -Pattern "Registered tunnel connection" -Quiet) { $registered = $true } else { Start-Sleep -Milliseconds 500 }
}
Start-Sleep -Seconds 2
$resolved = $false
for ($i = 0; $i -lt 8 -and -not $resolved; $i++) {
    try { Resolve-DnsName ([uri]$url).Host -ErrorAction Stop | Out-Null; $resolved = $true } catch { Start-Sleep -Seconds 2 }
}
if ($resolved) { Write-Host "   The address is reachable from this network." -ForegroundColor Green }
else { Write-Host "   Warning: this network can't look up the tunnel address. If phones can't open it, use the phone hotspot." -ForegroundColor Yellow }

# ---- 2. app ---------------------------------------------------------------
Write-Step "Starting the app (the Join QR will point to $url)..."
$env:PUBLIC_URL = $url
$env:PORT = "$Port"

# ---- 3. browser, once the app answers -------------------------------------
$dashboard = "http://localhost:$Port/lecturer"
Start-Job -ScriptBlock {
    param($u)
    for ($i = 0; $i -lt 40; $i++) {
        try { Invoke-WebRequest $u -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process $u; return } catch { Start-Sleep -Milliseconds 500 }
    }
} -ArgumentList $dashboard | Out-Null

try {
    py run.py   # prints the lecturer PIN; runs until Ctrl+C
}
finally {
    Write-Step "Stopping the tunnel..."
    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force }
    Get-Job | Remove-Job -Force
}
