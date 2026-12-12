# Daily backup (runs at 02:00 from Task Scheduler; Backup-Now.cmd runs it at any time).
#  1. Base backup inside the server's backup volume: with the WAL archived every 5 minutes it allows a
#     point-in-time restore (D-37) and is what Restore-Test.cmd checks.
#  2. Complete copies (dumps) of the booking database and the sign-in database, copied to BACKUP_DIR on Windows,
#     together with the settings file. Copy BACKUP_DIR to an external disk or cloud drive regularly.
# The result is recorded and shown on the administrator's System health page.
param([switch]$Scheduled)
. (Join-Path $PSScriptRoot 'common.ps1')
$cfg = Read-EnvFile
$dir = $cfg['BACKUP_DIR']
New-Item -ItemType Directory -Force $dir | Out-Null
if ($Scheduled) { Start-Transcript -Path (Join-Path $dir 'backup-log.txt') -Append | Out-Null }

$ok = $true
$ts = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$stamp = Get-Date -Format 'yyyyMMdd-HHmm'
$start = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
try {
    Write-Step "Backup $stamp"
    Assert-Docker

    $r = Invoke-InContainer 'db' 'sh' @"
set -e
pg_basebackup -U resort_migrator -D /backups/base/$ts -Fp -Xs -c fast
echo $ts > /backups/base/LATEST
ls -1d /backups/base/2* | sort | head -n -7 | xargs -r rm -rf
OLDEST=`$(ls -1d /backups/base/2* | sort | head -1)
SEG=`$(sed -n 's/^START WAL LOCATION: .* (file \([0-9A-F]*\))/\1/p' `$OLDEST/backup_label)
[ -n "`$SEG" ] && pg_archivecleanup /backups/wal `$SEG || true
mkdir -p /backups/dumps
pg_dump -U resort_migrator -d resort -Fc -f /backups/dumps/resort-$stamp.dump
pg_dump -U resort_migrator -d keycloak -Fc -f /backups/dumps/keycloak-$stamp.dump
ls -1t /backups/dumps/resort-*.dump | tail -n +3 | xargs -r rm -f
ls -1t /backups/dumps/keycloak-*.dump | tail -n +3 | xargs -r rm -f
echo BACKUP-DONE
"@
    if ($r.Code -ne 0 -or $r.Output -notmatch 'BACKUP-DONE') { throw "Backup inside the database container failed: $($r.Output)" }
    Write-Ok 'Base backup and database copies made'

    Invoke-Compose cp "db:/backups/dumps/resort-$stamp.dump" (Join-Path $dir "resort-$stamp.dump")
    Invoke-Compose cp "db:/backups/dumps/keycloak-$stamp.dump" (Join-Path $dir "keycloak-$stamp.dump")
    $settingsDir = Join-Path $dir 'settings'
    New-Item -ItemType Directory -Force $settingsDir | Out-Null
    Copy-Item $EnvFile (Join-Path $settingsDir 'production.env') -Force
    $size = [math]::Round(((Get-Item (Join-Path $dir "resort-$stamp.dump")).Length / 1MB), 2)
    Write-Ok "Copied to $dir (booking database $size MB)"

    $keep = 30
    if ($cfg['BACKUP_KEEP_DAYS']) { $keep = [int]$cfg['BACKUP_KEEP_DAYS'] }
    Get-ChildItem $dir -Filter '*.dump' | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$keep) } | Remove-Item -Force
    Write-Ok "Copies older than $keep days removed"
} catch {
    $ok = $false
    Write-Fail $_.Exception.Message
}

$end = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$okSql = if ($ok) { 'true' } else { 'false' }
$copied = $dir.Replace('\', '/').Replace("'", '')
$rec = Invoke-InContainer 'db' 'sh' @"
psql -q -v ON_ERROR_STOP=1 -U resort_migrator -d resort <<'SQL'
INSERT INTO resort_app.backup_runs (kind, started_at, finished_at, succeeded, details)
VALUES ('BASE_BACKUP', '$start', '$end', $okSql, '{"label": "$ts", "dump": "resort-$stamp.dump", "copied_to": "$copied"}');
SQL
"@
if ($rec.Code -ne 0) { Write-Warn "Result not recorded on System health: $($rec.Output)" }

if ($ok) { Write-Ok 'Backup finished' } else { Write-Fail 'BACKUP FAILED - see the messages above' }
if ($Scheduled) { Stop-Transcript | Out-Null }
if (-not $ok) { exit 1 }
