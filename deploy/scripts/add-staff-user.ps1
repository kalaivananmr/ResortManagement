# Add a staff member (sign-in account with a role). They choose their own password and set up the
# authenticator app at the first sign-in. To disable or reset accounts later, see the Deployment Guide, section 8.
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-Docker
Write-Step 'Add a staff member'
$roles = [ordered]@{ '1' = 'RESERVATIONS'; '2' = 'FRONT_DESK'; '3' = 'ACCOUNTS'; '4' = 'ADMIN' }
Write-Host '    Roles: 1 = Reservations   2 = Front desk   3 = Accounts   4 = Administrator'
$choice = ''
while (-not $roles.Contains($choice)) { $choice = Read-Default '    Role number' '2' }
$un = ''
while ($un -notmatch '^[A-Za-z0-9._-]{3,40}$') { $un = Read-Default '    User name (letters, digits, dot, dash; no spaces)' '' }
$fn = Read-Default '    First name' ''
$ln = Read-Default '    Last name' ''
$em = Read-Default '    E-mail (optional)' ''
$pw = New-StaffUser $un $fn $ln $em $roles[$choice]
Write-Ok "Created '$un' with role $($roles[$choice])"
Write-Host ''
Write-Host "    TEMPORARY PASSWORD:  $pw" -ForegroundColor Yellow
Write-Host '    Give it to the staff member in person. At the first sign-in they choose a new password and'
Write-Host '    scan a QR code with an authenticator app on their phone.'
