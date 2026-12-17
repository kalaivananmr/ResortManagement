# Restore the system from a backup copy (after a disk failure, a new server, or a serious mistake).
# EVERYTHING ENTERED AFTER THAT BACKUP IS LOST. On a new server: first copy the settings file from the
# backup folder (settings\production.env) to C:\ProgramData\LakshmiResort\, run Install.cmd, then this.
param([string]$ResortDump, [string]$KeycloakDump)
. (Join-Path $PSScriptRoot 'common.ps1')
$cfg = Read-EnvFile
Assert-Docker

if (-not $ResortDump) {
    $latest = Get-ChildItem $cfg['BACKUP_DIR'] -Filter 'resort-*.dump' -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
    if (-not $latest) { throw "No backup copies (resort-*.dump) found in $($cfg['BACKUP_DIR'])" }
    Write-Host '    Available backup copies (newest first):'
    $all = Get-ChildItem $cfg['BACKUP_DIR'] -Filter 'resort-*.dump' | Sort-Object Name -Descending | Select-Object -First 10
    $all | ForEach-Object { Write-Host "      $($_.Name)   $($_.LastWriteTime)" }
    $name = Read-Default '    File to restore' $latest.Name
    $ResortDump = Join-Path $cfg['BACKUP_DIR'] $name
}
if (-not (Test-Path $ResortDump)) { throw "File not found: $ResortDump" }
if (-not $KeycloakDump) {
    $guess = Join-Path (Split-Path $ResortDump) ((Split-Path $ResortDump -Leaf) -replace '^resort-', 'keycloak-')
    if (Test-Path $guess) { $KeycloakDump = $guess }
}

Write-Host ''
Write-Host "    Booking data from : $ResortDump" -ForegroundColor Yellow
if ($KeycloakDump) { Write-Host "    Staff accounts from: $KeycloakDump" -ForegroundColor Yellow }
else { Write-Warn 'No matching keycloak-*.dump: staff accounts stay as they are now.' }
Write-Host '    Everything entered after this backup will be LOST.' -ForegroundColor Red
$confirm = Read-Host '    Type RESTORE to continue'
if ($confirm -ne 'RESTORE') { Write-Host '    Cancelled. Nothing was changed.'; return }

Write-Step 'Making a safety copy of the current data first'
& (Join-Path $PSScriptRoot 'backup.ps1')

Write-Step 'Stopping the booking and sign-in services'
Invoke-Compose stop api keycloak proxy

function Restore-One([string]$File, [string]$Database) {
    $leaf = Split-Path $File -Leaf
    Invoke-Compose cp $File "db:/tmp/$leaf"
    $r = Invoke-InContainer 'db' 'sh' "pg_restore -U resort_migrator -d $Database --clean --if-exists --single-transaction /tmp/$leaf && rm -f /tmp/$leaf && echo RESTORED"
    if ($r.Output -notmatch 'RESTORED') { throw "Restore of $Database failed: $($r.Output)" }
    Write-Ok "$Database restored from $leaf"
}

try {
    Write-Step 'Restoring'
    Restore-One $ResortDump 'resort'
    if ($KeycloakDump) { Restore-One $KeycloakDump 'keycloak' }
} finally {
    Write-Step 'Starting the services again'
    Invoke-Compose up -d
}
if (Wait-SystemReady 10) { Write-Ok 'Restore finished. Sign in and check the latest bookings.' }
else { Write-Fail 'The system did not become ready. Run Collect-Logs.cmd and send the file to support.' }
