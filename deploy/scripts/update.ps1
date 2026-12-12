# Install a new release: replace this program folder with the new one (the settings stay in
# C:\ProgramData\LakshmiResort), then run Update.cmd. A backup is made first; database changes apply by themselves.
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-Docker
Write-Step 'Backup before the update'
& (Join-Path $PSScriptRoot 'backup.ps1')
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw 'The backup failed, so the update was not started.' }
Write-Step 'Building and starting the new release (5 to 15 minutes)'
Set-AdminApiSecret | Out-Null
Invoke-Compose up -d --build
if (Wait-SystemReady 15) { Sync-SignInAddress; Sync-AdminApi; Write-Ok 'Update finished.' }
else { Write-Fail 'The new release did not become ready. Run Collect-Logs.cmd and send the file to support.' }
