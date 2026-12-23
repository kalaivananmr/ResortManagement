# Quarterly restore test (A19, D-37: RTO and RPO 30 minutes). Restores the latest base backup plus the archived
# WAL into a separate, temporary database container and compares it with the live data. Nothing live changes.
# The result is recorded and shown on System health. Windows version of infra/backup/restore_test.sh.
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-Docker
$name = 'lakshmi-restore-test'
$vol = "$($Project)_dbbackups"
$start = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$t0 = Get-Date

Write-Step 'Restore test: closing the current log segment'
Invoke-InContainer 'db' 'sh' 'psql -q -U resort_migrator -d resort -c "SELECT pg_switch_wal()" >/dev/null' | Out-Null
Start-Sleep -Seconds 3
$latest = (Invoke-InContainer 'db' 'sh' 'cat /backups/base/LATEST').Output.Trim()
if (-not $latest) { throw 'No base backup yet. Run Backup-Now.cmd first.' }
Write-Ok "Latest base backup: $latest"

function Invoke-Docker {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $out = & docker @args 2>&1
    $ErrorActionPreference = $old
    return (($out | ForEach-Object { "$_" }) -join "`n")
}
Invoke-Docker rm -f $name | Out-Null
$inner = "set -e; mkdir -p /var/lib/postgresql/data && cp -a /backups/base/$latest/. /var/lib/postgresql/data/; " +
         "rm -f /var/lib/postgresql/data/postmaster.pid; touch /var/lib/postgresql/data/recovery.signal; " +
         "echo restore_command = \'cp /backups/wal/%f %p\' >> /var/lib/postgresql/data/postgresql.auto.conf; " +
         "echo archive_mode = off >> /var/lib/postgresql/data/postgresql.auto.conf; " +
         "chown -R postgres:postgres /var/lib/postgresql/data && chmod 700 /var/lib/postgresql/data; " +
         "exec su-exec postgres postgres -D /var/lib/postgresql/data"
Write-Step 'Restoring into a temporary database (this can take a few minutes)'
Invoke-Docker run -d --name $name -v "$($vol):/backups:ro" -e POSTGRES_PASSWORD=unused --entrypoint sh postgres:16-alpine -c $inner | Out-Null

$ready = $false
for ($i = 0; $i -lt 360; $i++) {
    $o = Invoke-Docker exec $name psql -U resort_migrator -d resort -tAc 'SELECT NOT pg_is_in_recovery()'
    if ($o.Trim() -eq 't') { $ready = $true; break }
    Start-Sleep -Seconds 5
}
$restoreMin = [math]::Round(((Get-Date) - $t0).TotalMinutes, 1)

function Get-Live([string]$Sql) { return (Invoke-InContainer 'db' 'sh' "psql -U resort_migrator -d resort -tAc `"$Sql`"").Output.Trim() }
function Get-Restored([string]$Sql) { return (Invoke-Docker exec $name psql -U resort_migrator -d resort -tAc $Sql).Trim() }

$rBook = 0; $lBook = 0; $rPay = 0; $lPay = 0; $loss = -1; $ok = $false
if ($ready) {
    $rBook = [int](Get-Restored 'SELECT count(*) FROM resort_app.bookings'); $lBook = [int](Get-Live 'SELECT count(*) FROM resort_app.bookings')
    $rPay  = [int](Get-Restored 'SELECT count(*) FROM resort_app.payments'); $lPay  = [int](Get-Live 'SELECT count(*) FROM resort_app.payments')
    $rLast = [double](Get-Restored 'SELECT extract(epoch FROM max(created_at)) FROM resort_app.audit_logs')
    $lLast = [double](Get-Live 'SELECT extract(epoch FROM max(created_at)) FROM resort_app.audit_logs')
    $loss = [math]::Round(($lLast - $rLast) / 60, 1)
    $ok = ($restoreMin -le 30 -and $loss -le 30)
}
Invoke-Docker rm -f $name | Out-Null
$end = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$okSql = if ($ok) { 'true' } else { 'false' }
$inv = [System.Globalization.CultureInfo]::InvariantCulture
$details = '{"base_backup": "' + $latest + '", "restore_minutes": ' + $restoreMin.ToString($inv) + ', "data_loss_minutes": ' + $loss.ToString($inv) +
           ', "bookings_restored": ' + $rBook + ', "bookings_live": ' + $lBook + ', "payments_restored": ' + $rPay + ', "payments_live": ' + $lPay + '}'
Invoke-InContainer 'db' 'sh' @"
psql -q -U resort_migrator -d resort <<'SQL'
INSERT INTO resort_app.backup_runs (kind, started_at, finished_at, succeeded, details)
VALUES ('RESTORE_TEST', '$start', '$end', $okSql, '$details');
SQL
"@ | Out-Null

Write-Host ''
Write-Host "    Restore time : $restoreMin minutes (limit 30)"
Write-Host "    Data loss    : $loss minutes (limit 30)"
Write-Host "    Bookings     : $rBook restored, $lBook live    Payments: $rPay restored, $lPay live"
if ($ok) { Write-Ok 'Restore test PASSED (recorded on System health)' } else { Write-Fail 'Restore test FAILED (recorded on System health). Contact support.' }
