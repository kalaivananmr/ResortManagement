# Collect the system's recent messages into one zip file for support. Passwords are not included.
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-Docker
$stamp = Get-Date -Format 'yyyyMMdd-HHmm'
$work = Join-Path $env:TEMP "lakshmi-logs-$stamp"
New-Item -ItemType Directory -Force $work | Out-Null
Write-Step 'Collecting messages'
foreach ($svc in @('proxy', 'web', 'api', 'keycloak', 'db')) {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $text = & docker compose -p $Project -f $ComposeFile --env-file $EnvFile logs --no-color --tail 3000 $svc 2>&1
    $ErrorActionPreference = $old
    Set-Content -Path (Join-Path $work "$svc.log") -Value $text -Encoding UTF8
}
& (Join-Path $PSScriptRoot 'status.ps1') *> (Join-Path $work 'status.txt')
$cfg = Read-EnvFile
$safe = $cfg.Keys | Where-Object { $_ -notmatch 'PASSWORD|SECRET|KEY|TOKEN' } | Sort-Object | ForEach-Object { "$_=$($cfg[$_])" }
Set-Content -Path (Join-Path $work 'settings-without-secrets.txt') -Value $safe -Encoding ASCII
$zip = Join-Path ([Environment]::GetFolderPath('Desktop')) "lakshmi-resort-logs-$stamp.zip"
Compress-Archive -Path (Join-Path $work '*') -DestinationPath $zip -Force
Remove-Item $work -Recurse -Force
Write-Ok "Saved on the desktop: $zip  (send this file to support)"
