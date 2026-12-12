# Production deployment (Windows server)

**Start with `Lakshmi_Resort_Deployment_Guide_v1.2.docx` in this folder.** It is written for the person at the resort and covers everything step by step. This page is a short summary for a technician.

## Release 1.5.0 (12 December 2026)
Install it like any release: replace the program folder, then run `Update.cmd` on Windows or `sudo lakshmi update` on Linux. The update makes a backup, then applies database change 0024 when the api starts. The api image now includes the DejaVu fonts (for the rupee sign in PDFs), so the first update takes a little longer.

* **Booking form in the WhatsApp chat.** When a guest asks to book and has not given everything, the chatbot sends a **Booking form** button instead of asking question by question: check-in and check-out dates picked on a calendar, the number of adults, the number of children and each child's age. The chatbot checks the form (dates not passed, check-out after check-in, at least one adult, one age per child, ages up to 17) and replies with the availability, the number of nights and the price from the booking engine, with the booking link as before. A mistake is explained and the form is sent again. A guest who types everything in one message still gets the answer directly.
  * With the real WhatsApp connection the form is a WhatsApp Flow that must be published once: set `WHATSAPP_BUSINESS_ACCOUNT_ID` in the settings file, run `docker compose exec api python -m app.whatsapp_flow publish`, put the printed id in `WHATSAPP_BOOKING_FLOW_ID` and restart. Until then the chatbot asks in text, as before. The simulator shows the form already.
* **Reserve by replying YES.** After the chatbot quotes a stay, the guest can reply YES (or BOOK, CONFIRM, RESERVE) to reserve it: the dates are held as a WhatsApp booking in the guest's name (recorded as made by the "WhatsApp assistant"), the guest accepts the booking terms and house rules by that reply (the quote says so, with the house rules link), WhatsApp updates are switched on, and one message comes back with the booking number, how long the dates are held, the payment link and the UPI QR code. Paying confirms the booking as usual, and the confirmation with the rules PDF follows. A quote older than the quote validity is checked again first; dates taken meanwhile are explained. YES with no quote waiting is the usual opt-in.
* **The property name everywhere.** Guest pages, the browser tab, the online payment window, My bookings and the WhatsApp messages use the name under Resort configuration > Property details > Property name instead of a fixed "Lakshmi Resort".
* **Rules and regulations as a PDF with the booking confirmation.** When a booking is confirmed, the guest receives on WhatsApp a PDF with the booking details and the terms and house rules the guest accepted (the corporate package terms for a corporate outing).
* **The bill as a PDF at check-out.** When check-out is marked, the invoice is issued (as before) and sent to the guest's WhatsApp as a PDF with the stay details. Once WhatsApp accepts it, the booking shows **Bill sent** (booking page and bookings list). The booking page has **Send bill PDF on WhatsApp** to send it again; an invoice issued after check-out is sent the same way.
* WhatsApp rules still apply: the guest must have agreed to WhatsApp messages (the tick box when booking, or replying YES to the chatbot), otherwise the message goes by email when the guest has one and the bill is not marked sent. More than 24 hours after the guest's last message, WhatsApp accepts the PDFs only through approved templates with a document header: create `booking_rules_v1` and `stay_bill_v1` in WhatsApp Manager (names editable under Chatbot & messages).

## Release 1.4.0 (11 December 2026)
Install it like any release: replace the program folder (settings stay outside it), then run `Update.cmd` on Windows or `sudo lakshmi update` on Linux. The update makes a backup first, then applies database change 0023 when the api starts (and 0017 to 0022 if the server is still on 1.2.0). Rebuild the two Android apps only if you want the new version number on them; the 1.3.0 apps keep working.

* **Accounts, month view: pick the year and the month.** Two lists, Year (the last ten years) and Month, with Prev / Next and This month buttons, instead of the single month box.
* **Account categories** (Resort configuration > Account categories; administrator). The heads of expense and of other income can be added and deleted. An expense head can be marked "not counted in profit" (like Asset purchase) and any head "needs a note". A head that already has entries is removed from the lists but kept for those entries and still shown in the reports where it has amounts; adding the same name again brings it back. At least one head of each kind stays. The Expenses menu (front desk app) offers the same expense heads.
* **Other income.** Accounts has "Add other income" (hall rent, produce sold, interest and so on, under the income heads). It is added to the turnover from guests to give Total income, which the profit is worked out from. Voided like an expense, never deleted. The financial-year table and the CSV for the accountant have the other-income heads and Total income.
* Database change 0023: table `account_categories` (with the existing heads) and table `incomes`; expense heads are no longer a fixed list.

## Release 1.3.0 (9 and 10 December 2026)
Install it like any release: replace the program folder (settings stay outside it), then run `Update.cmd` on Windows or `sudo lakshmi update` on Linux. The update makes a backup first, then applies database changes 0017 to 0022 when the api starts.

* **Whole villa only.** The villa is booked only as a whole; rooms (R1, R2, R3) are no longer shown on any page: availability, bookings, front desk, kitchen sheet, reports, date blocks, the dashboard and the guest pages. The "Rooms can be booked separately" setting and the room lists were removed from Configuration and from Villa & pricing (formerly "Rooms & pricing"). A property type still set to "Resort" becomes "Villa". Where the booking terms still carry the original sample sentence about booking rooms separately, a new terms version takes effect with only that sentence changed.
* **Corporate package** (day outing, whole villa, price per person, food included). Off until the administrator switches it on under Configuration and sets the minimum and maximum persons. It has its own terms, which are sent by WhatsApp and email when the booking is confirmed.
* **Staff accounts from the portal.** Administrators add staff under User access configuration. The update creates the sign-in service's `resort-admin-api` client and puts `KEYCLOAK_ADMIN_API_SECRET` in the settings file.
* **GST can be switched off.** Resort configuration > Charge GST. Off = no GST on new quotes and bookings (stay, extra guests, meals, corporate package, service charges), and their invoices are plain invoices without a GSTIN. Bookings already made keep their GST. A single tax rule can also be removed under Villa & pricing > Taxes (it stays in the history). Database change 0020.
* **No tax rule never blocks a booking.** A stay, meal, service charge or corporate package that no tax rule applies to is now booked without tax, instead of being refused (for example "No tax rule applies to the corporate package").
* **Calendars.** Picking the check-in (From) date moves the check-out (To) date to the next day; for a corporate day outing the To date is the same day. Availability colours each day: available green, booked light blue, in progress (held, payment awaited) grey.
* **Payment link and UPI QR code on WhatsApp.** On New phone booking, "Hold dates and share link on WhatsApp" holds the dates and sends the guest one WhatsApp message with the payment link and the UPI QR code; the booking page has "Share payment link and QR code on WhatsApp" to send it again. Until the resort's WhatsApp Business account is connected, the WhatsApp simulator opens showing the message. With the real connection, WhatsApp allows the QR picture only within 24 hours of the guest's last message.
* **Accounts** (menu Payments > Accounts; Accountant and Administrator). Income is worked out from the guests' payments (cash basis, India dates: received in cash and digitally, less refunds, less the GST inside them, plus security-deposit deductions kept = turnover excluding GST). Expenses are entered under Electricity (EB), Maintenance, Food, Grocery, Salary, Bank & gateway charges, Other, and Asset purchase (shown separately, not taken off profit). A wrong entry is voided with a reason, never edited or deleted. Net profit or loss for each month, and the financial-year summary (1 April – 31 March) with a CSV download for the accountant. Cash paid to one person above ₹10,000 in a day is flagged (income tax section 40A(3)). Design: `docs/designs/accounts.md`. Database change 0021.
* **Android apps for the owner and the front desk** (no sign-in on the phone). *Lakshmi Owner* shows every menu except Administration; *Lakshmi Front Desk* shows only Front desk and a new **Expenses** menu: check-in and check-out (early check-in, late check-out, ID copies), the meals (food bill), the bill (tax invoice) and payment receipts, cash and UPI received at the desk, the UPI QR code, and expenses; the server refuses everything else to it. Each app carries its own key, made under Administration > User access configuration > Mobile apps (only a hash is stored; switch an app off there if a phone is lost). Build the two APKs on the server with `mobileuild-apks.ps1 -ServerUrl https://<the resort's address> -IssueKeys`; see `mobile/README.md`. The phone must reach the server's public HTTPS address with a real certificate (`TLS_MODE=<email>`, Let's Encrypt); `TLS_MODE=internal` does not work for the apps. Database change 0022.
* **Bills on WhatsApp.** The booking page has "Share bill on WhatsApp" and "Share food bill on WhatsApp"; the tax invoice and payment receipt pages have "Share on WhatsApp". WhatsApp opens with the guest's number and the bill as the message, ready to send. Cash or UPI can now also be recorded while the guest is staying (checked in), and the bill can be issued after check-out.
* **Phone screens.** The staff portal fits a phone: the menu opens from a Menu button.
* **Other changes:** the security deposit at check-in is optional; guests' personal data is no longer anonymised automatically (it can still be run by hand, and a guest's deletion request is still handled); the UPI QR code can be shared to WhatsApp or downloaded.

## What runs
One Windows 10/11 Pro computer with Docker Desktop runs everything. Docker Compose project `lakshmi-resort-prod` (`docker-compose.yml` here):

| Service | Role |
|---|---|
| `proxy` (Caddy) | The only published ports: 80 and 443 (tcp and udp). HTTPS via Let's Encrypt (`TLS_MODE=<email>`) or its own CA (`TLS_MODE=internal`, office only). `/api` goes to api, `/auth` goes to keycloak, everything else to web. `/auth/admin` is refused from public IP addresses. |
| `web` | React portal, built with same-origin API and OIDC addresses |
| `api` | FastAPI. On start: `python -m app.preflight` (refuses development secrets and test shortcuts when `APP_ENV=production`), migrations, seed (no sample GST details or promo codes) |
| `keycloak` | Keycloak 26 in production mode on PostgreSQL, under `/auth`. Realm `keycloak/realm-lakshmi-resort.json`: no test users, no password grant, TOTP required |
| `db` | PostgreSQL 16 (`resort` and `keycloak` databases), WAL archived every 5 minutes or less |

Settings and secrets: `C:\ProgramData\LakshmiResort\production.env`, written by the installer (outside the program folder, so a new release can replace this folder).

## Tools (double-click)
`Install.cmd` (as administrator) · `Start.cmd` · `Stop.cmd` · `Status.cmd` · `Add-Staff-User.cmd` · `Backup-Now.cmd` · `Restore.cmd` (as administrator) · `Restore-Test.cmd` · `Update.cmd` · `Export-Certificate.cmd` · `Register-Backup-Task.cmd` · `Collect-Logs.cmd`. The PowerShell scripts are in `scripts/` and work with Windows PowerShell 5.1.

## Modes
* **Pilot** (`PAYMENT_GATEWAY=simulator`, `ALLOW_SIMULATORS=true`): practice payment page, no money moves.
* **Live** (`PAYMENT_GATEWAY=razorpay` plus keys): the simulator routes are switched off.
* Guests' online self-booking needs an SMS provider for OTP codes. Only the `dummy` sender exists so far, so in production guests cannot sign in until a provider is added.

## Manual equivalent
```
docker compose -p lakshmi-resort-prod -f deploy/docker-compose.yml --env-file C:\ProgramData\LakshmiResort\production.env up -d --build
```
