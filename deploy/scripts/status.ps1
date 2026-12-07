# Show whether every part of the system is running.
. (Join-Path $PSScriptRoot 'common.ps1')
$cfg = Read-EnvFile
Write-Step "Lakshmi Resort status  ($($cfg['SITE_URL']))"
if (-not (Test-DockerRunning)) { Write-Fail 'Docker Desktop is not running. Open it from the Start menu, or run Start.cmd.'; return }

$parts = [ordered]@{
    proxy    = 'Front door (HTTPS)'
    web      = 'Web pages'
    api      = 'Booking service'
    keycloak = 'Sign-in service'
    db       = 'Database'
}
$allOk = $true
foreach ($k in $parts.Keys) {
    $h = Get-ContainerHealth $k
    $ok = ($h -eq 'running' -or $h -eq 'running healthy')
    if ($k -eq 'api' -and $ok) { $ok = Test-ApiReady; if (-not $ok) { $h = 'running, not answering yet' } }
    $label = $parts[$k].PadRight(22)
    if ($ok) { Write-Ok "$label $h" } else { Write-Fail "$label $h"; $allOk = $false }
}
$mode = 'LIVE payments (Razorpay)'
if ($cfg['PAYMENT_GATEWAY'] -ne 'razorpay') { $mode = 'PILOT mode: practice payments, no money moves' }
Write-Host ''
Write-Host "    Payments: $mode"
$last = Get-ChildItem -Path $cfg['BACKUP_DIR'] -Filter 'resort-*.dump' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($last) { Write-Host "    Last backup copy: $($last.Name)  ($($last.LastWriteTime))" } else { Write-Warn 'No backup copy found yet. Run Backup-Now.cmd.' }
Write-Host ''
if ($allOk) { Write-Ok 'Everything is running.' } else { Write-Warn 'Something is not running. Try Start.cmd; if it stays red, run Collect-Logs.cmd and send the file to support.' }
