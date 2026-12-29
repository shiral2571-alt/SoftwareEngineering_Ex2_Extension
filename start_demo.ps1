<#
Start the demo with one command:
  1. open a Cloudflare quick tunnel and make sure its https address is really online,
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
# Sometimes Cloudflare hands out an address that never appears on the internet, and phones then say
# "server not found". So the address is checked with a public DNS service, and replaced if needed.
function Open-Tunnel($attempt) {
    $log = Join-Path $env:TEMP ("cloudflared-demo-{0}-{1}.log" -f $PID, $attempt)
    $process = Start-Process cloudflared -ArgumentList "tunnel --url http://localhost:$Port" `
        -RedirectStandardError $log -RedirectStandardOutput "$log.out" -WindowStyle Hidden -PassThru
    # If this window is closed with X, nothing below runs. This hidden helper then stops the tunnel.
    Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoProfile", "-Command", `
        "Wait-Process -Id $PID -ErrorAction SilentlyContinue; Stop-Process -Id $($process.Id) -Force -ErrorAction SilentlyContinue"
    $address = $null; $registered = $false
    $deadline = (Get-Date).AddSeconds($TunnelTimeoutSec)
    while (-not ($address -and $registered) -and (Get-Date) -lt $deadline -and -not $process.HasExited) {
        Start-Sleep -Milliseconds 500
        if (-not (Test-Path $log)) { continue }
        $m = Select-String -Path $log -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
        if ($m) { $address = $m.Matches[0].Value }
        $registered = [bool](Select-String -Path $log -Pattern "Registered tunnel connection" -Quiet)
    }
    return @{ Process = $process; Url = $address; Log = $log }
}

function Test-Published($address) {
    # "yes" / "no" / "unknown" (when this network blocks the public DNS service)
    $answer = "unknown"
    for ($i = 0; $i -lt 10; $i++) {
        Start-Sleep -Seconds 2
        try {
            $r = Invoke-RestMethod "https://cloudflare-dns.com/dns-query?name=$(([uri]$address).Host)&type=A" `
                -Headers @{ accept = "application/dns-json" } -TimeoutSec 5
            if ($r.Answer) { return "yes" }
            $answer = "no"
        } catch { }
    }
    return $answer
}

$tunnel = $null; $url = $null
for ($attempt = 1; $attempt -le 4 -and -not $url; $attempt++) {
    Write-Step "Opening the Cloudflare tunnel (attempt $attempt of 4)..."
    $t = Open-Tunnel $attempt
    $published = if ($t.Url) { Test-Published $t.Url } else { "no" }
    if ($published -eq "no") {
        Write-Host "   This address did not go online. Getting another one..." -ForegroundColor Yellow
        if (-not $t.Process.HasExited) { Stop-Process -Id $t.Process.Id -Force }
        continue
    }
    $tunnel = $t.Process; $url = $t.Url
    Write-Host "   Tunnel: $url" -ForegroundColor Green
    if ($published -eq "yes") { Write-Host "   The address is online: phones can open it." -ForegroundColor Green }
    else { Write-Host "   Could not check the address from this network. Try it on a phone before the class starts." -ForegroundColor Yellow }
}
if (-not $url) {
    Write-Host "No working tunnel address after 4 attempts. Try a phone hotspot, or use the cloud address (docs/DEPLOY.md)." -ForegroundColor Red
    Write-Host "cloudflared log: $($t.Log)"
    exit 1
}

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
