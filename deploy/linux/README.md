# Lakshmi Resort on a Linux server (Ubuntu, Hyper-V VM)

`lakshmi` is the management tool for a Linux server: the counterpart of the Windows `.cmd` files.
It expects the program in `/opt/lakshmi-resort` and the settings in `/etc/lakshmi-resort/production.env`,
as on the Muttram Villa server (VM `muttram-server`, 192.168.1.200).

```
sudo lakshmi status              Is everything running? When was the last backup?
sudo lakshmi start | stop        Start or stop the system
sudo lakshmi add-staff           Add a staff member (temporary password shown once)
sudo lakshmi backup              Back up now (also runs every night at 02:00)
sudo lakshmi drive-setup         One-time: also send each backup, encrypted, to Google Drive
sudo lakshmi drive-list          List the copies in Google Drive
sudo lakshmi restore [FILE]      Put back a backup copy (asks before changing anything)
sudo lakshmi restore-from-drive  Download a copy from Google Drive (also on a new server)
sudo lakshmi restore-test        Check that the backups can really be restored (nothing live changes)
sudo lakshmi export-certificate  Save the certificate staff computers must trust
sudo lakshmi collect-logs        Collect messages for support (no passwords)
sudo lakshmi update              Install a new release after copying it into /opt/lakshmi-resort
sudo lakshmi sync-signin         Point the sign-in service at SITE_URL again
sudo lakshmi install-cron        (Re)create the nightly backup schedule
sudo lakshmi install             First installation (safe to run again: keeps the settings)
```

## A. Start the backups on the existing server (do this first)

1. **Copy the tool to the server.** On the Windows host, in a Command Prompt:
   ```
   scp -r G:\NATDM\LakshmiResort\deploy\linux muttramadmin@192.168.1.200:/tmp/
   ```
   Then on the server (SSH as muttramadmin):
   ```
   sudo cp -r /tmp/linux /opt/lakshmi-resort/deploy/
   ```
2. **Set the clock to Indian time**, so that "02:00" means 2 o'clock at night in India:
   ```
   sudo timedatectl set-timezone Asia/Kolkata
   ```
3. **Schedule the nightly backup** (this also makes the `lakshmi` command available):
   ```
   sudo bash /opt/lakshmi-resort/deploy/linux/lakshmi install-cron
   ```
4. **Make the first backup now** and check it:
   ```
   sudo lakshmi backup
   sudo lakshmi status
   ```
   The copies are in `/var/backups/lakshmi-resort` (the `BACKUP_DIR` setting).

## B. Copy every backup to Google Drive (encrypted)

Every night, after the backup, the server sends a copy to a folder `LakshmiResort-Backups` in a Google Drive.
It is **encrypted on the server first**: Google, and anyone who opens the Drive, sees only scrambled names
and contents. Copies older than 30 days (`BACKUP_KEEP_DAYS`) are removed from the Drive automatically.
A backup is small (well under 100 MB), so a free Google account is enough.

You need:

- **A Google account for the backups.** Best: a separate account owned by the resort (for example a new
  Gmail address), not a staff member's personal account.
- **A recovery password** (at least 12 characters). Write it down and keep it in a safe place **away from
  the server**. Without it the Drive copies can never be opened, not even by support.

Steps:

1. On the **Windows host** (it has a web browser):
   - download rclone for Windows (64-bit) from https://rclone.org/downloads/ and unzip it, for example
     to `C:\rclone`;
   - open a Command Prompt in that folder and run:
     ```
     rclone authorize "drive" "eyJzY29wZSI6ImRyaXZlLmZpbGUifQ"
     ```
     The code at the end limits access to the files rclone creates itself: it cannot see anything else
     in the Drive;
   - a browser opens: sign in with the backup Google account and press **Allow**;
   - the Command Prompt then shows a long text between `--->` and `<---End paste`. Copy that text
     (it starts with `{"access_token"`).
2. On the **server**:
   ```
   sudo lakshmi drive-setup
   ```
   Paste the text, then type the recovery password twice. The tool sends a small test file through the
   encryption, reads it back and removes it.
3. Send the first copy and check:
   ```
   sudo lakshmi backup
   sudo lakshmi drive-list
   ```
   In the Google Drive you now see a folder `LakshmiResort-Backups` with scrambled names inside.

Every backup run is recorded on the administrator's **System health** page; a run where the Google Drive
copy failed is shown as failed.

## C. If the server is lost: rebuild from Google Drive

1. Create a new Ubuntu VM, install Docker Engine, and copy the program folder to `/opt/lakshmi-resort`.
2. Connect the **same** Google account with the **same** recovery password:
   `sudo bash /opt/lakshmi-resort/deploy/linux/lakshmi drive-setup`
3. `sudo lakshmi restore-from-drive`: it lists the copies, downloads and decrypts the one you choose,
   and puts the settings file back in `/etc/lakshmi-resort/`.
4. `sudo lakshmi install` (it keeps those settings).
5. `sudo lakshmi restore <the file shown in step 3>`: bookings, payments and staff accounts come back.

## D. Install a new release

Copy the new release over `/opt/lakshmi-resort` (the settings in `/etc/lakshmi-resort` stay), then
`sudo lakshmi update`. It makes a backup first and stops if the backup fails.

## E. Connect WhatsApp (when the Meta account is ready, release 1.5.0 and later)

1. In `/etc/lakshmi-resort/production.env` set `WHATSAPP_PROVIDER=meta`, `WHATSAPP_PHONE_NUMBER_ID`,
   `WHATSAPP_ACCESS_TOKEN` (the permanent system-user token), `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` and
   `WHATSAPP_BUSINESS_ACCOUNT_ID`, then `sudo lakshmi stop && sudo lakshmi start`.
2. In the Meta app, set the webhook to `https://<the resort's address>/api/webhooks/whatsapp` with the same verify
   token, and subscribe to `messages`. The address must be reachable from the internet over HTTPS.
3. Publish the booking form once:
   `sudo docker exec lakshmi-resort-prod-api-1 python -m app.whatsapp_flow publish`.
   Put the printed id in `WHATSAPP_BOOKING_FLOW_ID` and `sudo lakshmi stop && sudo lakshmi start`. Until then the chatbot asks for the
   dates and guests in text.
4. In WhatsApp Manager create the message templates the resort uses outside the 24-hour window. Their names are
   under Chatbot & messages; `booking_rules_v1` and `stay_bill_v1` need a document header (the PDFs), and
   `payment_check_v1` (release 1.6.0) an image header and two quick-reply buttons, "Yes, received" and
   "No, not received".
5. (Release 1.6.0) In the staff portal, Resort configuration > Property details, set the UPI ID and the
   **Payment check WhatsApp number** (the owner's own mobile). Guests then pay by the UPI QR code and send the
   screenshot; that number answers Yes / No and Yes confirms the booking. Publish the booking form again (step 3)
   so taken dates cannot be picked in it.

## What runs by itself

| When | What |
|---|---|
| Every minute | The booking service checks Razorpay for UPI payments that were made but not yet confirmed (no incoming connection needed) |
| Every night at 02:00 | Backup, copy to `/var/backups/lakshmi-resort`, encrypted copy to Google Drive |
| 1 January, April, July, October at 03:30 | Restore test (nothing live changes) |

The log of these runs is `/var/backups/lakshmi-resort/backup-log.txt`.
