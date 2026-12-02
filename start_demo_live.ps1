# start_demo_live.ps1
# NeuroTwinAI-Lite Live Demo Session Launcher (ESP32 Live Telemetry)

$ErrorActionPreference = "Stop"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " NeuroTwinAI-Lite — LIVE HARDWARE TELEMETRY DEMO SESSION" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

$root = $PSScriptRoot
$backendEnvPath = Join-Path $root "backend\.env"
$secretsHPath = Join-Path $root "firmware\neurotwin_esp32\secrets.h"

# 1. Check backend\.env has NEUROTWIN_DEVICE_KEY
if (-not (Test-Path $backendEnvPath)) {
    Write-Host "[ERROR] backend\.env not found. Please create it or run Task 1 setup." -ForegroundColor Red
    exit 1
}
$backendEnvContent = Get-Content $backendEnvPath -Raw
if ($backendEnvContent -notmatch "NEUROTWIN_DEVICE_KEY=\s*(\S+)") {
    Write-Host "[ERROR] NEUROTWIN_DEVICE_KEY is missing from backend\.env." -ForegroundColor Red
    exit 1
}
$envKey = $Matches[1]
$keyPrefix = $envKey.Substring(0, [Math]::Min(4, $envKey.Length))
Write-Host "[OK] backend\.env contains NEUROTWIN_DEVICE_KEY (prefix: $keyPrefix...)" -ForegroundColor Green

# 2. Parse ipconfig for hotspot adapter "Local Area Connection*" and compare with SERVER_IP in secrets.h
$hotspotIp = $null
$ipconfigText = ipconfig
$lines = $ipconfigText -split "`r?`n"
$inHotspot = $false
foreach ($line in $lines) {
    if ($line -match "adapter\s+Local Area Connection\*") {
        $inHotspot = $true
        continue
    }
    if ($inHotspot -and $line -match "^\S") {
        $inHotspot = $false
    }
    if ($inHotspot -and $line -match "IPv4 Address[.\s]+:\s*([0-9.]+)") {
        $hotspotIp = $Matches[1].Trim()
        break
    }
}

if ($hotspotIp) {
    Write-Host "[OK] Hotspot IPv4 detected: $hotspotIp (adapter 'Local Area Connection*')" -ForegroundColor Green
} else {
    Write-Host "[WARN] Could not automatically detect hotspot IPv4 adapter 'Local Area Connection*'. Defaulting to 192.168.137.1." -ForegroundColor Yellow
    $hotspotIp = "192.168.137.1"
}

if (Test-Path $secretsHPath) {
    $secretsContent = Get-Content $secretsHPath -Raw
    if ($secretsContent -match '#define\s+SERVER_IP\s+"([^"]+)"') {
        $serverIpInSecrets = $Matches[1].Trim()
        if ($serverIpInSecrets -eq $hotspotIp) {
            Write-Host "[OK] secrets.h SERVER_IP matches hotspot IP ($serverIpInSecrets)" -ForegroundColor Green
        } else {
            Write-Host "[WARN] secrets.h SERVER_IP ($serverIpInSecrets) differs from hotspot IP ($hotspotIp)!" -ForegroundColor Red
            Write-Host "       The ESP32 might not be able to connect unless firmware is updated with matching SERVER_IP." -ForegroundColor Red
        }
    }
}

# 3. Check Windows Firewall inbound rule for TCP 8000 on Private profile
Write-Host "`n--- Checking Windows Firewall for TCP 8000 (Private profile) ---" -ForegroundColor Cyan
$ruleName = "NeuroTwinAI-Lite Port 8000"
$ruleExists = $false

$netshOutput = netsh advfirewall firewall show rule name="$ruleName" 2>$null
if ($LASTEXITCODE -eq 0 -and $netshOutput -match "$ruleName") {
    $ruleExists = $true
}

if ($ruleExists) {
    Write-Host "[OK] Windows Firewall rule '$ruleName' exists." -ForegroundColor Green
} else {
    Write-Host "[NOTICE] Inbound firewall rule for port 8000 on Private profile not found." -ForegroundColor Yellow
    $exactCmd = "netsh advfirewall firewall add rule name=`"$ruleName`" dir=in action=allow protocol=TCP localport=8000 profile=private"
    Write-Host "Exact command to add the firewall rule:" -ForegroundColor Yellow
    Write-Host "  $exactCmd" -ForegroundColor White
    $answer = Read-Host "Would you like to add this firewall rule now (requires administrator prompt)? (y/N)"
    if ($answer -eq 'y' -or $answer -eq 'Y') {
        Start-Process netsh -ArgumentList "advfirewall firewall add rule name=`"$ruleName`" dir=in action=allow protocol=TCP localport=8000 profile=private" -Verb RunAs -Wait
        Write-Host "Firewall rule creation requested." -ForegroundColor Green
    } else {
        Write-Host "Skipping firewall rule addition. (You can run the command above manually if needed.)" -ForegroundColor Gray
    }
}

# 4. Warning that 0.0.0.0 exposes the API on the hotspot network
Write-Host "`n****************************************************************" -ForegroundColor Yellow
Write-Host " WARNING: Binding to 0.0.0.0 exposes the NeuroTwinAI-Lite API" -ForegroundColor Yellow
Write-Host " across the entire hotspot network ($hotspotIp:8000)." -ForegroundColor Yellow
Write-Host " Ensure you are connected only to your private 'NeuroTwin' hotspot!" -ForegroundColor Yellow
Write-Host "****************************************************************`n" -ForegroundColor Yellow

# 5. Start Backend and Frontend in separate windows
Write-Host "Starting FastAPI Backend (0.0.0.0:8000)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000"

Write-Host "Starting Vite Frontend (npm run dev)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm run dev"

# 6. Print URLs
Write-Host "`n============================================================" -ForegroundColor Green
Write-Host " NeuroTwinAI-Lite Demo Services Started!" -ForegroundColor Green
Write-Host " - Frontend (Browser UI)    : http://localhost:5173" -ForegroundColor White
Write-Host " - Backend API (Local)      : http://127.0.0.1:8000" -ForegroundColor White
Write-Host " - Backend API (Hotspot)    : http://$hotspotIp:8000" -ForegroundColor White
Write-Host " - ESP32 WebSocket Endpoint : ws://$hotspotIp:8000/ws/device/PAT-004?key=$keyPrefix..." -ForegroundColor White
Write-Host "============================================================" -ForegroundColor Green

