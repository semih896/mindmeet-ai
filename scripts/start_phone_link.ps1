<#
.SYNOPSIS
  MindMeet AI • Tek Komutla Telefondan Açılabilir Anlık HTTPS Linki (Cloudflare Quick Tunnel)
.DESCRIPTION
  Hesap veya kredi kartı gerektirmez. Neon PostgreSQL'e bağlı tek-port FastAPI + React SPA
  ve arka plan worker'ını başlatır; telefon için gerçek HTTPS (mikrofon + PWA destekli) bağlantı üretir.
#>
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$cf = Join-Path $Root '.local\cloudflared.exe'
if (-not (Test-Path $cf)) {
    Write-Host '[MindMeet] Resmi cloudflared indiriliyor...'
    New-Item -ItemType Directory -Force -Path (Join-Path $Root '.local') | Out-Null
    Invoke-WebRequest -UseBasicParsing `
        -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' `
        -OutFile $cf
}

$ca = 'C:\Program Files\Git\mingw64\etc\ssl\certs\ca-bundle.crt'
if (-not (Test-Path $ca)) {
    $ca = & .\.venv\Scripts\python.exe -c "import certifi; print(certifi.where())"
}
$env:SSL_CERT_FILE = $ca

$logFile = Join-Path $Root '.local\quick_tunnel.log'
if (Test-Path $logFile) { Remove-Item -Force $logFile }

Write-Host '[MindMeet] Cloudflare HTTPS tüneli başlatılıyor...'
$cfProc = Start-Process -FilePath $cf `
    -ArgumentList 'tunnel', '--url', 'http://127.0.0.1:8000', '--no-autoupdate', '--protocol', 'http2', '--logfile', $logFile `
    -PassThru -NoNewWindow

$tunnelUrl = $null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    if (Test-Path $logFile) {
        $m = Select-String -Path $logFile -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches
        if ($m) {
            $tunnelUrl = $m.Matches[0].Value
            break
        }
    }
}
if (-not $tunnelUrl) {
    Stop-Process -Id $cfProc.Id -Force -ErrorAction SilentlyContinue
    throw 'Cloudflare tünel adresi alınamadı. .local\quick_tunnel.log dosyasını kontrol edin.'
}

Write-Host ''
Write-Host '==================================================================' -ForegroundColor Green
Write-Host "  TELEFON / CANLI HTTPS LINKI : $tunnelUrl" -ForegroundColor Cyan
Write-Host '  (Bu pencere açık olduğu sürece telefondan ve her yerden açılır)' -ForegroundColor Yellow
Write-Host '==================================================================' -ForegroundColor Green
Write-Host ''

$workerProc = Start-Process -FilePath (Join-Path $Root '.venv\Scripts\python.exe') `
    -ArgumentList 'services/worker/main.py' `
    -PassThru -NoNewWindow

try {
    $env:PYTHONPATH = Join-Path $Root 'services\api'
    $env:SERVE_STATIC_DIR = Join-Path $Root 'apps\web\dist'
    $env:APP_URL = $tunnelUrl
    $env:API_URL = $tunnelUrl
    $env:ALLOWED_ORIGINS = "$tunnelUrl,http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:8000"
    $env:SESSION_COOKIE_SECURE = 'true'
    & .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips='*'
} finally {
    Stop-Process -Id $workerProc.Id -Force -ErrorAction SilentlyContinue
    Stop-Process -Id $cfProc.Id -Force -ErrorAction SilentlyContinue
}
