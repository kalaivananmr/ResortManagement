# Stop the system (data is kept). Use before Windows updates that restart the server, or before a restore.
. (Join-Path $PSScriptRoot 'common.ps1')
Write-Step 'Stopping Lakshmi Resort (no data is lost)'
Assert-Docker
Invoke-Compose stop
Write-Ok 'Stopped. Start it again with Start.cmd.'
