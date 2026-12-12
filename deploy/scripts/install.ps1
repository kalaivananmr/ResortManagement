# Lakshmi Resort - first installation on the server (also safe to run again: it keeps existing settings).
. (Join-Path $PSScriptRoot 'common.ps1')

Write-Host ''
Write-Host '=============================================================' -ForegroundColor Cyan
Write-Host '   Lakshmi Resort Booking Management System - Installation' -ForegroundColor Cyan
Write-Host '=============================================================' -ForegroundColor Cyan

Write-Step 'Step 1 of 6: checking Docker Desktop'
Assert-Docker
Write-Ok 'Docker Desktop is running'

Write-Step 'Step 2 of 6: settings'
if (Test-Path $EnvFile) {
    Write-Ok "Existing settings found in $EnvFile (they are kept)"
    $cfg = Read-EnvFile
} else {
    New-Item -ItemType Directory -Force $ConfigDir | Out-Null
    Write-Host ''
    Write-Host '    Will guests book from the internet (on their own phones and computers)?'
    Write-Host '    Answer Y only if the resort has a domain name (for example book.lakshmiresort.in) pointing to'
    Write-Host '    this office, and ports 80 and 443 are forwarded from the router to this computer.'
    Write-Host '    Answer N to use the system inside the office network only (staff computers and phones on Wi-Fi).'
    $internet = Read-YesNo '    Internet access' $false
    if ($internet) {
        $address = Read-Default '    Domain name (without https://)' ''
        while (-not $address -or $address -match '[/:\s]') { $address = Read-Default '    Domain name, for example book.lakshmiresort.in' '' }
        $email = Read-Default '    E-mail address for certificate notices' ''
        while ($email -notmatch '^[^@\s]+@[^@\s]+\.[^@\s]+$') { $email = Read-Default '    A valid e-mail address' '' }
        $tls = $email
    } else {
        # Phones usually cannot find a Windows computer by its name, so the network (IP) address is the default.
        $ip = ''
        try {
            $ip = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } |
                   Select-Object -First 1).IPv4Address.IPAddress
        } catch { }
        if (-not $ip) { $ip = $env:COMPUTERNAME.ToLower() }
        Write-Host "    This server's network address appears to be $ip. It must not change: ask whoever looks after the"
        Write-Host '    router to "reserve" it for this computer (Deployment Guide, step 1).'
        $address = Read-Default '    Address staff will type to reach this server' $ip
        $tls = 'internal'
    }
    Write-Host ''
    Write-Host '    Online payments: do you have the LIVE Razorpay keys (Key Id, Key Secret, Webhook Secret)?'
    Write-Host '    If not, the system runs in PILOT mode: a practice payment page is used and NO MONEY MOVES.'
    $live = Read-YesNo '    Enter Razorpay keys now' $false
    $gw = 'simulator'; $sim = 'true'; $kid = ''; $ksec = ''; $whsec = ''
    if ($live) {
        $kid   = Read-Default '    Razorpay Key Id (starts with rzp_live_)' ''
        $ksec  = Read-Default '    Razorpay Key Secret' ''
        $whsec = Read-Default '    Razorpay Webhook Secret (the one you type in the Razorpay dashboard)' ''
        if ($kid -and $ksec -and $whsec) { $gw = 'razorpay'; $sim = 'false' }
        else { Write-Warn 'Some keys were empty: continuing in PILOT mode. Add them later in production.env.' }
    }
    $backupDir = Read-Default '    Folder for the daily backup copies (an external or second disk is best)' (Join-Path $env:SystemDrive 'LakshmiResortBackups')

    $lines = @(
        '# Lakshmi Resort - production settings. KEEP THIS FILE SECRET AND KEEP A COPY IN A SAFE PLACE.',
        '# Without it the database and the copies of guests'' ID documents cannot be opened after a restore.',
        "# Created $(Get-Date -Format 'yyyy-MM-dd HH:mm') on $env:COMPUTERNAME",
        '',
        '# Address everyone uses (staff and guests) and how its HTTPS certificate is obtained',
        "SITE_ADDRESS=$address",
        "SITE_URL=https://$address",
        "TLS_MODE=$tls",
        '',
        '# Passwords and keys (generated; do not change after the first start)',
        "MIGRATOR_DB_PASSWORD=$(New-Secret 24)",
        "RUNTIME_DB_PASSWORD=$(New-Secret 24)",
        "KEYCLOAK_DB_PASSWORD=$(New-Secret 24)",
        "KC_ADMIN_PASSWORD=$(New-Secret 16)",
        "GUEST_TOKEN_SECRET=$(New-Secret 32)",
        "OTP_HMAC_SECRET=$(New-Secret 32)",
        "ID_COPY_KEY=$(New-FernetKey)",
        '',
        '# Payments (Razorpay). PAYMENT_GATEWAY=simulator with ALLOW_SIMULATORS=true is PILOT mode: no money moves.',
        "PAYMENT_GATEWAY=$gw",
        "ALLOW_SIMULATORS=$sim",
        "RAZORPAY_KEY_ID=$kid",
        "RAZORPAY_KEY_SECRET=$ksec",
        "RAZORPAY_WEBHOOK_SECRET=$whsec",
        '',
        '# WhatsApp (Meta Cloud API). dummy = messages are kept in the outbox and not sent.',
        'WHATSAPP_PROVIDER=dummy',
        'WHATSAPP_API_VERSION=v21.0',
        'WHATSAPP_PHONE_NUMBER_ID=',
        'WHATSAPP_ACCESS_TOKEN=',
        'WHATSAPP_APP_SECRET=',
        'WHATSAPP_VERIFY_TOKEN=',
        '# Booking form in WhatsApp: business account id, and the id printed by: python -m app.whatsapp_flow publish',
        'WHATSAPP_BUSINESS_ACCOUNT_ID=',
        'WHATSAPP_BOOKING_FLOW_ID=',
        '',
        '# SMS and e-mail: no provider connected yet (dummy). Guests cannot receive sign-in codes until SMS is connected.',
        'SMS_PROVIDER=dummy',
        'EMAIL_PROVIDER=dummy',
        '',
        '# Backups',
        "BACKUP_DIR=$backupDir",
        'BACKUP_KEEP_DAYS=30'
    )
    Set-Content -Path $EnvFile -Value $lines -Encoding ASCII
    # Only administrators and the installing user may read the settings file.
    try {
        $acl = Get-Acl $EnvFile
        $acl.SetAccessRuleProtection($true, $false)
        foreach ($who in @('BUILTIN\Administrators', 'NT AUTHORITY\SYSTEM', "$env:USERDOMAIN\$env:USERNAME")) {
            $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule($who, 'FullControl', 'Allow')))
        }
        Set-Acl $EnvFile $acl
    } catch { Write-Warn "Could not restrict access to the settings file: $($_.Exception.Message)" }
    Write-Ok "Settings saved to $EnvFile"
    $cfg = Read-EnvFile
}

Set-AdminApiSecret | Out-Null
Write-Step 'Step 3 of 6: building and starting the system (the first time takes 5 to 15 minutes)'
Invoke-Compose up -d --build
Write-Ok 'Containers started'

Write-Step 'Step 4 of 6: waiting until the system is ready'
if (-not (Wait-SystemReady 15)) {
    Write-Fail 'The system did not become ready in 15 minutes. Run Collect-Logs.cmd and send the file to support.'
    throw 'System not ready'
}
Write-Ok 'Sign-in service and booking service are ready'
Sync-SignInAddress
Sync-AdminApi

Write-Step 'Step 5 of 6: first administrator account'
$admins = Invoke-InContainer 'db' 'sh' "psql -tA -U resort_migrator -d keycloak -c `"SELECT count(*) FROM user_entity u JOIN realm r ON r.id = u.realm_id WHERE r.name = 'lakshmi-resort'`""
if ($admins.Code -eq 0 -and [int]($admins.Output.Trim()) -gt 0) {
    Write-Ok 'Staff accounts already exist (use Add-Staff-User.cmd to add more)'
} else {
    Write-Host '    Create the account of the person who will administer the system.'
    $un = Read-Default '    User name (no spaces)' 'admin'
    $fn = Read-Default '    First name' 'Resort'
    $ln = Read-Default '    Last name' 'Administrator'
    $em = Read-Default '    E-mail (optional)' ''
    $pw = New-StaffUser $un $fn $ln $em 'ADMIN'
    Write-Ok "Administrator '$un' created"
    Write-Host ''
    Write-Host "    TEMPORARY PASSWORD:  $pw" -ForegroundColor Yellow
    Write-Host '    Write it down now. At the first sign-in the system asks for a new password and for an'
    Write-Host '    authenticator app (Google Authenticator or Microsoft Authenticator) on the phone.'
}

Write-Step 'Step 6 of 6: certificate and daily backup'
if ($cfg['TLS_MODE'] -eq 'internal') {
    & (Join-Path $PSScriptRoot 'export-certificate.ps1') -InstallHere
}
try {
    & (Join-Path $PSScriptRoot 'register-backup-task.ps1')
} catch { Write-Warn "Daily backup task not registered: $($_.Exception.Message). Run Register-Backup-Task.cmd as administrator." }

$summary = @(
    "Lakshmi Resort - installed $(Get-Date -Format 'yyyy-MM-dd HH:mm') on $env:COMPUTERNAME",
    '',
    "Staff portal and guest booking : $($cfg['SITE_URL'])",
    "Guest booking page             : $($cfg['SITE_URL'])/book",
    "Guest 'My bookings' area       : $($cfg['SITE_URL'])/my",
    "Sign-in administration         : $($cfg['SITE_URL'])/auth/admin   (user kcadmin, password: KC_ADMIN_PASSWORD in the settings file)",
    "Settings file (secret)         : $EnvFile",
    "Backups                        : $($cfg['BACKUP_DIR'])",
    "Payments                       : $(if ($cfg['PAYMENT_GATEWAY'] -eq 'razorpay') { 'LIVE (Razorpay)' } else { 'PILOT mode - practice payments, no money moves' })"
)
$summaryFile = Join-Path $ConfigDir 'INSTALLATION-SUMMARY.txt'
Set-Content -Path $summaryFile -Value $summary -Encoding ASCII
Write-Host ''
Write-Host '=============================================================' -ForegroundColor Green
$summary | ForEach-Object { Write-Host "  $_" }
Write-Host '=============================================================' -ForegroundColor Green
Write-Host "  (This summary is saved in $summaryFile)"
if ($cfg['PAYMENT_GATEWAY'] -ne 'razorpay') {
    Write-Warn 'PILOT mode: online payments are practice only. See the Deployment Guide, "Going live".'
}
