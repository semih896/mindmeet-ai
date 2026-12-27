# MindMeet AI yerel PostgreSQL 18 geliştirme kümesi yöneticisi
# Mevcut sistem PostgreSQL kurulumuna dokunmadan .local/pgdata içinde 55432 portunda çalışır.
param(
    [ValidateSet("start", "stop", "status", "reset")]
    [string]$Action = "start"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$PgBin = "C:\Program Files\PostgreSQL\18\bin"
$DataDir = Join-Path $Root ".local\pgdata"
$LogFile = Join-Path $Root ".local\pg.log"
$EnvFile = Join-Path $Root ".env"
$Port = 55432

if (!(Test-Path "$PgBin\initdb.exe")) {
    throw "PostgreSQL 18 bin dizini bulunamadı: $PgBin"
}

function Parse-DbCreds {
    if (!(Test-Path $EnvFile)) {
        python (Join-Path $Root "scripts\gen_secrets.py") | Out-Null
    }
    $lines = Get-Content $EnvFile
    $appUrl = ($lines | Where-Object { $_ -match "^DATABASE_URL=" }) -replace "^DATABASE_URL=", ""
    $adminUrl = ($lines | Where-Object { $_ -match "^DATABASE_ADMIN_URL=" }) -replace "^DATABASE_ADMIN_URL=", ""
    if ($appUrl -match "://([^:]+):([^@]+)@") { $appUser = $Matches[1]; $appPass = $Matches[2] }
    if ($adminUrl -match "://([^:]+):([^@]+)@") { $adminUser = $Matches[1]; $adminPass = $Matches[2] }
    return @{ AppUser=$appUser; AppPass=$appPass; AdminUser=$adminUser; AdminPass=$adminPass }
}

if ($Action -eq "status") {
    & "$PgBin\pg_ctl.exe" -D $DataDir status
    exit $LASTEXITCODE
}

if ($Action -eq "stop") {
    if (Test-Path "$DataDir\postmaster.pid") {
        & "$PgBin\pg_ctl.exe" -D $DataDir -m fast stop
    } else {
        Write-Output "PostgreSQL zaten durmuş."
    }
    exit 0
}

if ($Action -eq "reset") {
    if (Test-Path "$DataDir\postmaster.pid") {
        & "$PgBin\pg_ctl.exe" -D $DataDir -m immediate stop
    }
    if (Test-Path $DataDir) {
        Remove-Item -Recurse -Force $DataDir
    }
    $Action = "start"
}

$creds = Parse-DbCreds
New-Item -ItemType Directory -Force -Path (Join-Path $Root ".local") | Out-Null

$freshInit = $false
if (!(Test-Path "$DataDir\PG_VERSION")) {
    $freshInit = $true
    $pwFile = Join-Path $Root ".local\pg_init_pw.tmp"
    [System.IO.File]::WriteAllText($pwFile, $creds.AdminPass)
    try {
        & "$PgBin\initdb.exe" -D $DataDir -U $creds.AdminUser --pwfile=$pwFile --encoding=UTF8 --locale=C --auth-local=scram-sha-256 --auth-host=scram-sha-256
        if ($LASTEXITCODE -ne 0) { throw "initdb başarısız" }
    } finally {
        Remove-Item $pwFile -Force -ErrorAction SilentlyContinue
    }
    Add-Content "$DataDir\postgresql.conf" "`nlisten_addresses = '127.0.0.1'`nport = $Port`nmax_connections = 100`nshared_buffers = 128MB`nlog_timezone = 'UTC'`ntimezone = 'UTC'`n"
}

if (!(Test-Path "$DataDir\postmaster.pid")) {
    & "$PgBin\pg_ctl.exe" -D $DataDir -l $LogFile -w start
    if ($LASTEXITCODE -ne 0) { throw "pg_ctl start başarısız" }
}

$env:PGPASSWORD = $creds.AdminPass
try {
    # Ensure database and non-superuser app role exist (no BYPASSRLS, not table owner)
    $dbExists = & "$PgBin\psql.exe" -h 127.0.0.1 -p $Port -U $creds.AdminUser -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='mindmeet'"
    if ($dbExists -ne "1") {
        & "$PgBin\psql.exe" -h 127.0.0.1 -p $Port -U $creds.AdminUser -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE mindmeet OWNER $($creds.AdminUser);"
    }
    $roleExists = & "$PgBin\psql.exe" -h 127.0.0.1 -p $Port -U $creds.AdminUser -d mindmeet -tAc "SELECT 1 FROM pg_roles WHERE rolname='$($creds.AppUser)'"
    if ($roleExists -ne "1") {
        $sql = @"
CREATE ROLE $($creds.AppUser) LOGIN PASSWORD '$($creds.AppPass)' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
GRANT CONNECT ON DATABASE mindmeet TO $($creds.AppUser);
GRANT USAGE ON SCHEMA public TO $($creds.AppUser);
ALTER DEFAULT PRIVILEGES FOR ROLE $($creds.AdminUser) IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO $($creds.AppUser);
ALTER DEFAULT PRIVILEGES FOR ROLE $($creds.AdminUser) IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO $($creds.AppUser);
"@
        & "$PgBin\psql.exe" -h 127.0.0.1 -p $Port -U $creds.AdminUser -d mindmeet -v ON_ERROR_STOP=1 -c $sql
    } else {
        $sql = "ALTER ROLE $($creds.AppUser) WITH PASSWORD '$($creds.AppPass)' NOSUPERUSER NOBYPASSRLS;"
        & "$PgBin\psql.exe" -h 127.0.0.1 -p $Port -U $creds.AdminUser -d mindmeet -v ON_ERROR_STOP=1 -c $sql
    }
    & "$PgBin\psql.exe" -h 127.0.0.1 -p $Port -U $creds.AdminUser -d mindmeet -v ON_ERROR_STOP=1 -c "CREATE EXTENSION IF NOT EXISTS pgcrypto;"
    Write-Output "PostgreSQL 18 yerel kümesi hazır: 127.0.0.1:$Port / db=mindmeet / app_role=$($creds.AppUser) (NOBYPASSRLS)"
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
