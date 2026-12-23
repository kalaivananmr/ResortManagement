<#
.SYNOPSIS
  Builds the two Android apps of Lakshmi Resort (change request of 10 Dec 2026):
    LakshmiOwner-<version>.apk      every menu except Administration
    LakshmiFrontDesk-<version>.apk  check-in / check-out, food bill, bill, cash and UPI received, expenses

.DESCRIPTION
  The apps open without a sign-in: each carries its own app key, built into the APK. The key is made by the
  resort's server (Administration > User access configuration > Mobile apps, or -IssueKeys here) and only its
  hash is kept there. Making a new key switches the old app off, so build and hand out the new APKs together.

  The APKs are signed with the resort's own signing key, made on the first run and kept in -SigningDir. Keep that
  folder (and a copy of it in the backup): Android installs an update only when it is signed with the same key.

.EXAMPLE
  # On the server (Docker running): new keys for both apps, then build
  .\build-apks.ps1 -ServerUrl https://booking.example.in -IssueKeys

.EXAMPLE
  # Keys copied from Administration > User access configuration > Mobile apps
  .\build-apks.ps1 -ServerUrl https://booking.example.in -OwnerKey lrk_... -FrontDeskKey lrk_...
#>
param(
    [string]$ServerUrl = "",          # empty: the app asks for the address the first time it opens
    [string]$OwnerKey = "",
    [string]$FrontDeskKey = "",
    [switch]$IssueKeys,               # make new keys on the server running in Docker on this computer
    [ValidateSet("Both", "Owner", "FrontDesk")][string]$Only = "Both",
    [string]$Version = "1.6.0",
    [int]$VersionCode = 1,
    [string]$OutDir = (Join-Path $PSScriptRoot "..\..\Lakshmi_Resort_Release\apk"),
    [string]$SigningDir = (Join-Path $PSScriptRoot "..\..\Lakshmi_Resort_Release\android-signing")
)
$ErrorActionPreference = "Stop"
$project = Join-Path $PSScriptRoot "android"
$wantOwner = $Only -ne "FrontDesk"
$wantDesk = $Only -ne "Owner"

function Say($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
# Native tools (keytool, docker, gradle) write progress to stderr; PowerShell 5.1 would stop on it. Judge them by
# their exit code instead.
function Invoke-Native([scriptblock]$cmd) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $cmd 2>&1 | ForEach-Object { "$_" } } finally { $ErrorActionPreference = $old }
}

# ---- Java (the one inside Android Studio) and the Android SDK
if (-not $env:JAVA_HOME -or -not (Test-Path (Join-Path $env:JAVA_HOME "bin\java.exe"))) {
    $jbr = "C:\Program Files\Android\Android Studio\jbr"
    if (-not (Test-Path "$jbr\bin\java.exe")) { throw "Java not found. Install Android Studio, or set JAVA_HOME." }
    $env:JAVA_HOME = $jbr
}
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $env:LOCALAPPDATA "Android\Sdk" }
if (-not (Test-Path $sdk)) { throw "Android SDK not found at $sdk. Open Android Studio once to install it." }
"sdk.dir=" + ($sdk -replace '\\', '\\' -replace ':', '\:') | Set-Content -Encoding ascii (Join-Path $project "local.properties")

if ($ServerUrl -and $ServerUrl -notmatch '^https?://') { throw "ServerUrl must start with https:// (or http:// on the office network)" }
if ($ServerUrl -like "http://*") { Write-Warning "Plain http: the app key travels unencrypted. Use https for an address on the internet." }

# ---- app keys
if ($IssueKeys) {
    Say "Making new app keys on the server (the old apps stop working)"
    $api = docker ps --filter "label=com.docker.compose.service=api" --format "{{.Names}}" | Select-Object -First 1
    if (-not $api) { throw "The resort's API container is not running on this computer. Start it, or pass -OwnerKey / -FrontDeskKey." }
    if ($wantOwner) { $OwnerKey = ((Invoke-Native { docker exec $api python -m app.services.app_keys issue OWNER }) | Select-Object -Last 1).Trim() }
    if ($wantDesk) { $FrontDeskKey = ((Invoke-Native { docker exec $api python -m app.services.app_keys issue FRONT_DESK }) | Select-Object -Last 1).Trim() }
}
if ($wantOwner -and $OwnerKey -notlike "lrk_*") { throw "Owner app key missing: pass -OwnerKey lrk_... or -IssueKeys" }
if ($wantDesk -and $FrontDeskKey -notlike "lrk_*") { throw "Front desk app key missing: pass -FrontDeskKey lrk_... or -IssueKeys" }

# ---- signing key (made once, then kept)
New-Item -ItemType Directory -Force $SigningDir | Out-Null
$keystore = Join-Path $SigningDir "lakshmi-apps.jks"
$pwFile = Join-Path $SigningDir "keystore-password.txt"
if (-not (Test-Path $keystore)) {
    Say "Making the apps' signing key (first build only): $keystore"
    $pw = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 24 | ForEach-Object { [char]$_ })
    Invoke-Native { & "$env:JAVA_HOME\bin\keytool.exe" -genkeypair -keystore $keystore -storepass $pw -keypass $pw `
        -alias lakshmi -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=Lakshmi Resort Apps, O=Lakshmi Resort, C=IN" } | Out-Null
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $keystore)) { throw "keytool failed" }
    Set-Content -Encoding ascii $pwFile $pw
    Write-Host "KEEP the folder $SigningDir and copy it to the backup: updates of the apps need this key." -ForegroundColor Yellow
}
$pw = (Get-Content $pwFile -Raw).Trim()

# ---- build
$tasks = @()
if ($wantOwner) { $tasks += "assembleOwnerRelease" }
if ($wantDesk) { $tasks += "assembleFrontdeskRelease" }
Say "Building: $($tasks -join ', ')  (the first build downloads parts and takes several minutes)"
$props = @("-PserverUrl=$ServerUrl", "-PappVersion=$Version", "-PappVersionCode=$VersionCode",
           "-Pkeystore=$keystore", "-PkeystorePassword=$pw")
if ($wantOwner) { $props += "-PownerKey=$OwnerKey" }
if ($wantDesk) { $props += "-PfrontdeskKey=$FrontDeskKey" }
Push-Location $project
try {
    Invoke-Native { & .\gradlew.bat --no-daemon --console=plain @tasks @props }
    if ($LASTEXITCODE -ne 0) { throw "The Android build failed (see above)" }
} finally { Pop-Location }

# ---- copy out, and remove the keys from the build folder
New-Item -ItemType Directory -Force $OutDir | Out-Null
$made = @()
if ($wantOwner) {
    $o = Join-Path $OutDir "LakshmiOwner-$Version.apk"
    Copy-Item (Join-Path $project "app\build\outputs\apk\owner\release\app-owner-release.apk") $o -Force
    $made += $o
}
if ($wantDesk) {
    $f = Join-Path $OutDir "LakshmiFrontDesk-$Version.apk"
    Copy-Item (Join-Path $project "app\build\outputs\apk\frontdesk\release\app-frontdesk-release.apk") $f -Force
    $made += $f
}
Remove-Item -Recurse -Force (Join-Path $project "app\build") -ErrorAction SilentlyContinue

Say "Done"
$made | ForEach-Object { Write-Host "  $_" }
Write-Host @"

Install: copy the APK to the phone and open it (allow "Install unknown apps" for the file manager once).
Each APK carries its key: give the owner app only to the owner, and the front desk app only to the front desk
phone. A lost phone: Administration > User access configuration > Mobile apps > Switch off, then build again.
"@
