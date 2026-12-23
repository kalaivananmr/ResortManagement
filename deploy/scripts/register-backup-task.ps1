# Registers the daily backup (02:00) in Windows Task Scheduler, under the current user.
# The task runs while this user is signed in to the server (Docker Desktop also needs that).
param([string]$At = '02:00')
. (Join-Path $PSScriptRoot 'common.ps1')

$name = 'Lakshmi Resort daily backup'
$script = Join-Path $PSScriptRoot 'backup.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Scheduled"
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Description 'Backs up the Lakshmi Resort database every night (Deployment Guide, section 16).' -Force | Out-Null
Write-Ok "Daily backup scheduled at $At (Task Scheduler: '$name')"
