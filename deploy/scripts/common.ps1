# Shared helpers for the Lakshmi Resort installation scripts (Windows PowerShell 5.1 or later).
# Keep this file ASCII only: Windows PowerShell 5.1 reads scripts without a byte-order mark as ANSI.

$ErrorActionPreference = 'Stop'
$OutputEncoding = New-Object System.Text.UTF8Encoding $false

$Script:DeployDir   = Split-Path -Parent $PSScriptRoot
$Script:ComposeFile = Join-Path $DeployDir 'docker-compose.yml'
# Settings and secrets live outside the program folder, so a new release can replace the folder safely.
$Script:ConfigDir   = Join-Path $env:ProgramData 'LakshmiResort'
if ($env:LAKSHMI_CONFIG_DIR) { $Script:ConfigDir = $env:LAKSHMI_CONFIG_DIR }   # testing a second copy only
$Script:EnvFile     = Join-Path $ConfigDir 'production.env'
$Script:Project     = 'lakshmi-resort-prod'

function Write-Step([string]$Text) { Write-Host ""; Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text)   { Write-Host "    OK  $Text" -ForegroundColor Green }
function Write-Warn([string]$Text) { Write-Host "    !!  $Text" -ForegroundColor Yellow }
function Write-Fail([string]$Text) { Write-Host "    XX  $Text" -ForegroundColor Red }

function Read-Default([string]$Prompt, [string]$Default) {
    $suffix = ''
    if ($Default) { $suffix = " [$Default]" }
    $v = Read-Host "$Prompt$suffix"
    if ([string]::IsNullOrWhiteSpace($v)) { return $Default }
    return $v.Trim()
}

function Read-YesNo([string]$Prompt, [bool]$Default = $true) {
    $d = 'y/N'
    if ($Default) { $d = 'Y/n' }
    while ($true) {
        $v = Read-Host "$Prompt ($d)"
        if ([string]::IsNullOrWhiteSpace($v)) { return $Default }
        if ($v -match '^(y|yes)$') { return $true }
        if ($v -match '^(n|no)$') { return $false }
    }
}

function Read-EnvFile {
    if (-not (Test-Path $EnvFile)) { throw "Settings file not found: $EnvFile. Run Install.cmd first." }
    $h = @{}
    foreach ($line in Get-Content $EnvFile) {
        if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
        $i = $line.IndexOf('=')
        $h[$line.Substring(0, $i).Trim()] = $line.Substring($i + 1).Trim()
    }
    return $h
}

function New-Secret([int]$Bytes = 32) {
    $b = New-Object byte[] $Bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return (($b | ForEach-Object { $_.ToString('x2') }) -join '')
}

function New-FernetKey {
    $b = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return [Convert]::ToBase64String($b).Replace('+', '-').Replace('/', '_')
}

function New-TempPassword {
    # Meets the sign-in password policy: 10+ characters, upper case, digit, special character.
    $chars = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    $b = New-Object byte[] 10
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    $s = -join ($b | ForEach-Object { $chars[$_ % $chars.Length] })
    return "Lr-$s" + '7'
}

function Test-DockerRunning {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & docker info --format '{{.ServerVersion}}' *> $null
    $ok = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $old
    return $ok
}

function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Fail 'Docker Desktop is not installed. Install it first (see the Deployment Guide, step 2).'
        throw 'Docker Desktop is not installed'
    }
    if (Test-DockerRunning) { return }
    $exe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (Test-Path $exe) {
        Write-Host '    Starting Docker Desktop (this can take a minute or two)...'
        Start-Process $exe
    }
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 5
        if (Test-DockerRunning) { Write-Ok 'Docker Desktop is running'; return }
    }
    Write-Fail 'Docker Desktop did not start. Open Docker Desktop from the Start menu, wait until it says "Engine running", then try again.'
    throw 'Docker Desktop is not running'
}

# Run "docker compose" for the production installation. Throws when the command fails.
function Invoke-Compose {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & docker compose -p $Project -f $ComposeFile --env-file $EnvFile @args
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { throw "docker compose $($args -join ' ') failed (exit code $code)" }
}

# Same, but returns the output text instead of printing it.
function Get-ComposeOutput {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $out = & docker compose -p $Project -f $ComposeFile --env-file $EnvFile @args 2> $null
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { throw "docker compose $($args -join ' ') failed (exit code $code)" }
    return ($out -join "`n")
}

# Run a shell script inside a service container (script text goes in through standard input).
function Invoke-InContainer([string]$Service, [string]$Shell, [string]$Script) {
    # The script travels base64-encoded (plain ASCII) in an argument: Windows PowerShell 5.1 would add a byte-order
    # mark and CR characters to piped text, and mangles double quotes in native-command arguments.
    $text = ($Script -replace "`r", '').TrimEnd("`n") + "`n"
    $b64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($text))
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $out = & docker compose -p $Project -f $ComposeFile --env-file $EnvFile exec -T $Service sh -c "echo $b64 | base64 -d | $Shell -s" 2>&1
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    return @{ Code = $code; Output = (($out | ForEach-Object { "$_" }) -join "`n") }
}

function Get-ContainerHealth([string]$Service) {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $id = & docker compose -p $Project -f $ComposeFile --env-file $EnvFile ps -q $Service 2> $null
    $state = ''
    if ($id) {
        $state = & docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' $id 2> $null
    }
    $ErrorActionPreference = $old
    if (-not $state) { return 'not created' }
    return "$state".Trim()
}

function Test-ApiReady {
    $r = Invoke-InContainer 'api' 'sh' "python -c `"import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8010/api/ping', timeout=5).status == 200 else 1)`""
    return ($r.Code -eq 0)
}

function Wait-SystemReady([int]$Minutes = 15) {
    $deadline = (Get-Date).AddMinutes($Minutes)
    $kc = $false; $api = $false
    while ((Get-Date) -lt $deadline) {
        if (-not $kc)  { $kc  = ((Get-ContainerHealth 'keycloak') -eq 'running healthy') }
        if (-not $api) { $api = Test-ApiReady }
        if ($kc -and $api) { return $true }
        Write-Host '    ... still starting (sign-in service ready:' $kc ', booking service ready:' $api ')'
        Start-Sleep -Seconds 10
    }
    return $false
}

function ConvertTo-ShellQuoted([string]$Value) {
    return "'" + $Value.Replace("'", "'\''") + "'"
}

# Keycloak reads the realm file only on the very first start. If SITE_URL changes later (new router address, move
# from office-only to internet), the portal's sign-in addresses must follow, or sign-in fails. Safe to run every start.
function Sync-SignInAddress {
    $cfg = Read-EnvFile
    $url = $cfg['SITE_URL']
    $script = @"
set -e
K='/opt/keycloak/bin/kcadm.sh'
C='--config /tmp/kcadm-sync.config'
`$K config credentials `$C --server http://localhost:8080/auth --realm master --user kcadmin --password $(ConvertTo-ShellQuoted $cfg['KC_ADMIN_PASSWORD']) >/dev/null
trap 'rm -f /tmp/kcadm-sync.config' EXIT
ID=`$(`$K get clients `$C -r lakshmi-resort -q clientId=resort-web --fields id --format csv --noquotes)
`$K update clients/`$ID `$C -r lakshmi-resort -s 'redirectUris=["$url/*"]' -s 'webOrigins=["$url"]' -s 'rootUrl=$url' -s 'attributes."post.logout.redirect.uris"=$url/*'
echo SYNCED
"@
    $r = Invoke-InContainer 'keycloak' 'bash' $script
    if ($r.Output -match 'SYNCED') { Write-Ok "Sign-in address set to $url" }
    else { Write-Warn "Could not update the sign-in address: $($r.Output)" }
}

# Staff accounts from the User access page (CR-11): the booking service uses its own sign-in client, which may only
# manage the users of this realm. The secret is generated into the settings file before the containers start.
function Set-AdminApiSecret {
    $cfg = Read-EnvFile
    if ($cfg['KEYCLOAK_ADMIN_API_SECRET']) { return $false }
    Add-Content -Path $EnvFile -Encoding ASCII -Value @('', '# Staff accounts from the User access page (booking service -> sign-in service)',
                                                        "KEYCLOAK_ADMIN_API_SECRET=$(New-Secret 32)")
    return $true
}

function Sync-AdminApi {
    $cfg = Read-EnvFile
    $sec = ConvertTo-ShellQuoted $cfg['KEYCLOAK_ADMIN_API_SECRET']
    $script = @"
set -e
K='/opt/keycloak/bin/kcadm.sh'
C='--config /tmp/kcadm-api.config'
`$K config credentials `$C --server http://localhost:8080/auth --realm master --user kcadmin --password $(ConvertTo-ShellQuoted $cfg['KC_ADMIN_PASSWORD']) >/dev/null
trap 'rm -f /tmp/kcadm-api.config' EXIT
ID=`$(`$K get clients `$C -r lakshmi-resort -q clientId=resort-admin-api --fields id --format csv --noquotes)
if [ -z "`$ID" ]; then
  `$K create clients `$C -r lakshmi-resort -s clientId=resort-admin-api -s 'name=Booking service: staff accounts' -s enabled=true -s publicClient=false -s serviceAccountsEnabled=true -s standardFlowEnabled=false -s directAccessGrantsEnabled=false -s secret=$sec >/dev/null
else
  `$K update clients/`$ID `$C -r lakshmi-resort -s enabled=true -s secret=$sec
fi
`$K add-roles `$C -r lakshmi-resort --uusername service-account-resort-admin-api --cclientid realm-management --rolename manage-users --rolename view-users --rolename query-users --rolename view-realm
echo ADMIN-API-READY
"@
    $r = Invoke-InContainer 'keycloak' 'bash' $script
    if ($r.Output -match 'ADMIN-API-READY') { Write-Ok 'Staff accounts can be added from the User access page' }
    else { Write-Warn "The User access page cannot add staff accounts yet: $($r.Output)" }
}

# Create a staff member in the sign-in service with a temporary password. Returns the password.
function New-StaffUser([string]$Username, [string]$FirstName, [string]$LastName, [string]$Email, [string]$Role) {
    $cfg = Read-EnvFile
    $pw = New-TempPassword
    $u = ConvertTo-ShellQuoted $Username
    $emailArg = ''
    if ($Email) { $emailArg = "-s email=$(ConvertTo-ShellQuoted $Email) -s emailVerified=true" }
    $script = @"
set -e
K='/opt/keycloak/bin/kcadm.sh'
C='--config /tmp/kcadm-$PID.config'
`$K config credentials `$C --server http://localhost:8080/auth --realm master --user kcadmin --password $(ConvertTo-ShellQuoted $cfg['KC_ADMIN_PASSWORD']) >/dev/null
trap 'rm -f /tmp/kcadm-$PID.config' EXIT
`$K create users `$C -r lakshmi-resort -s username=$u -s enabled=true -s firstName=$(ConvertTo-ShellQuoted $FirstName) -s lastName=$(ConvertTo-ShellQuoted $LastName) $emailArg -s 'requiredActions=["UPDATE_PASSWORD","CONFIGURE_TOTP"]'
`$K set-password `$C -r lakshmi-resort --username $u --new-password $(ConvertTo-ShellQuoted $pw) --temporary
`$K add-roles `$C -r lakshmi-resort --uusername $u --rolename $Role
echo CREATED
"@
    $r = Invoke-InContainer 'keycloak' 'bash' $script
    if ($r.Code -ne 0 -or $r.Output -notmatch 'CREATED') {
        if ($r.Output -match 'exists') { throw "A user called '$Username' already exists." }
        throw "Could not create the user: $($r.Output)"
    }
    return $pw
}
