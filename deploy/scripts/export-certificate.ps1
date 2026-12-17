# Office-network installations (TLS_MODE=internal): save the server's own certificate authority so staff computers
# trust https://<server>. Run once after installation; copy the .crt file to each staff computer and install it.
param([switch]$InstallHere)
. (Join-Path $PSScriptRoot 'common.ps1')

$out = Join-Path $ConfigDir 'lakshmi-resort-certificate.crt'
Write-Step 'Saving the certificate of this server'
for ($i = 0; $i -lt 30; $i++) {
    $r = Invoke-InContainer 'proxy' 'sh' 'test -f /data/caddy/pki/authorities/local/root.crt && echo READY'
    if ($r.Output -match 'READY') { break }
    Start-Sleep -Seconds 2
}
Invoke-Compose cp proxy:/data/caddy/pki/authorities/local/root.crt $out
Write-Ok "Saved: $out"

if ($InstallHere) {
    try {
        Import-Certificate -FilePath $out -CertStoreLocation Cert:\LocalMachine\Root | Out-Null
        Write-Ok 'Installed on this computer (Trusted Root Certification Authorities)'
    } catch {
        Write-Warn 'Not installed on this computer (run as administrator to install it). Install it by hand as on the staff computers.'
    }
}
Write-Host ''
Write-Host '    On EACH staff computer: copy this file, double-click it, choose "Install Certificate",'
Write-Host '    "Local Machine", "Place all certificates in the following store", "Trusted Root Certification Authorities".'
Write-Host '    Then close and reopen the browser. (Details: Deployment Guide, step 6.)'
