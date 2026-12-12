# Lakshmi Resort Android apps

Two apps from one Android project (`android/`). Change request of 10 December 2026.

| App | Package | Sees |
|---|---|---|
| **Lakshmi Owner** | `com.lakshmiresort.owner` | Every menu except Administration (bookings, availability, payments, offline-payment verification, accounts, reports...) |
| **Lakshmi Front Desk** | `com.lakshmiresort.frontdesk` | Front desk and Expenses only: check-in, check-out, early check-in and late check-out, ID copies, meals (food bill), the bill (tax invoice) and receipts, cash and UPI received, UPI QR code, expenses, sharing bills on WhatsApp |

## How they work
* Each app shows the resort's web portal full screen (an Android WebView). There is **no sign-in**: each APK has its own **app key** built in, and the portal sends it with every request (`X-App-Key`).
* The server keeps only a hash of each key and gives each app a fixed user: *Lakshmi Owner* or *Lakshmi Front Desk*. Everything they do is recorded in the audit log under those names.
* The server refuses the front desk app anything outside its list (`backend/app/services/app_keys.py`, `FRONT_DESK_API`). For example, it cannot list all bookings, see accounts or reports, verify payments or change settings. The owner app cannot reach any Administration page.
* The app gives its key only to pages from the resort's own address. Links to WhatsApp (`wa.me`), UPI apps and the phone dialer open in those apps.
* **Print / PDF** on a bill or receipt opens Android's print screen, which can also save a PDF. CSV downloads, such as the year's accounts, are saved to Downloads.

## Building the APKs
On the server, or on any Windows computer with Android Studio:

```powershell
# On the server (Docker running). Makes new keys for both apps, then builds:
mobile\build-apks.ps1 -ServerUrl https://booking.example.in -IssueKeys

# Or with keys made under Administration > User access configuration > Mobile apps:
mobile\build-apks.ps1 -ServerUrl https://booking.example.in -OwnerKey lrk_... -FrontDeskKey lrk_...
```

* Output: `..\Lakshmi_Resort_Release\apk\LakshmiOwner-1.5.0.apk` and `LakshmiFrontDesk-1.5.0.apk`.
* The **signing key** is made on the first build in `..\Lakshmi_Resort_Release\android-signing\` (`lakshmi-apps.jks` and its password). **Keep that folder and back it up.** Android installs an update only if it is signed with the same key. To build on another computer, copy the folder there and pass `-SigningDir`.
* A new key switches off the app that has the old key straight away. Build the new APK and install it before you make the next key.
* Leave out `-ServerUrl` and the app asks for the address the first time it opens.
* Requirements: Android Studio (it provides Java and the Android SDK). The first build downloads Gradle parts, which takes several minutes.

## The server address
The phones must reach the server at its **public HTTPS address with a real certificate** (`TLS_MODE=<email>` in the server settings, Let's Encrypt). A certificate from the server's own CA (`TLS_MODE=internal`) is not trusted by Android, so the apps cannot use it. Plain `http://` works only on the office network, for testing, and the key then travels unencrypted.

## Installing on a phone
Copy the APK to the phone and open it. Allow "Install unknown apps" for the file manager once. Give the owner app only to the owner, and the front desk app only to the front desk phone.

## Lost or stolen phone
Go to Administration > User access configuration > Mobile apps and press **Switch off** for that app. It stops working at once. Then build the app again with a new key (`-IssueKeys -Only FrontDesk`, or `-Only Owner`) and install it on the new phone.

## Testing on this computer
The emulator (Android Studio's `Pixel_6`) reaches the development stack through `adb reverse`:

```powershell
adb reverse tcp:5180 tcp:5180; adb reverse tcp:8010 tcp:8010
mobile\build-apks.ps1 -ServerUrl http://localhost:5180 -IssueKeys -OutDir ..\Lakshmi_Resort_Release\apk-test-this-pc
adb install -r ..\Lakshmi_Resort_Release\apk-test-this-pc\LakshmiFrontDesk-1.5.0.apk
```

Keys belong to one server. APKs built against this computer's development database do not work with the production server.
