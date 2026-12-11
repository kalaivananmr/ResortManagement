# Start the system (for example after it was stopped). It also starts by itself when Docker Desktop starts.
. (Join-Path $PSScriptRoot 'common.ps1')
Write-Step 'Starting Lakshmi Resort'
Assert-Docker
Set-AdminApiSecret | Out-Null
Invoke-Compose up -d
if (Wait-SystemReady 10) {
    Sync-SignInAddress
    Sync-AdminApi
    $cfg = Read-EnvFile
    Write-Ok "Ready: $($cfg['SITE_URL'])"
} else {
    Write-Fail 'Not ready after 10 minutes. Run Status.cmd, then Collect-Logs.cmd if the problem stays.'
}
