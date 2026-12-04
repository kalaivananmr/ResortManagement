# Business decisions log

Answers given by the business owner. They add to or change Appendix A/B of spec v2.0.

| Date | Open item | Decision | How it is built (Phase 2) |
|---|---|---|---|
| 2026-11-28 | A2 – Inventory model (**changes the spec**) | The resort has 3 rooms. Each can be rented separately, or all together | `rooms` table; every hold, booking or block lists its rooms in `allocation_rooms`; a per-room exclusion constraint replaces the whole-resort one |
| 2026-11-28 | 1 – Standard occupancy | Set by the administrator | Per room (`rooms.standard_guest_count`), plus an optional whole-resort figure (`resort_configuration.standard_guest_count`; blank = sum of rooms) |
| 2026-11-28 | 8 – Tax | Added on top of the price; percentage set by the administrator | `tax_rules`, EXCLUSIVE only, with dates, scope and value bands per room-night. The accountant still has to confirm the rates |
| 2026-11-28 | 9 – Additional guest charges | Separate adult and child rates | Per extra guest per night above standard occupancy; settings for whether children use standard places and a free-child age |
| 2026-11-28 | D-16 – Customer accounts | OTP only, no login account | OTP request/verify gives a 30-minute guest session token |
| 2026-11-28 | D-28 – Rounding | Nearest ₹10 | Lines and tax are kept to the paisa; the total is rounded half up to the nearest ₹10 (`rounding_rule = NEAREST_10`) |

## Details the business left to administrator settings ("go with admin settings", 28 Nov 2026)

- Different guests can book different rooms on the same night.
- Whole-resort price: a package rate (pricing rule with no room) if one is set for the night; otherwise the room rates are added up.
- Adults take the standard places first. Children use the places left (setting `children_count_in_standard`).
- Children at or below `free_child_max_age` are not charged as extra guests.
- The tax band is chosen on the value per room per night. Rates are entered as rules, e.g. CGST and SGST.
- Only the final total is rounded.
- Shared areas (pool, lawn): not modelled. All guests follow the same house rules.

## SMS (28 Nov 2026)

- Until an SMS provider is configured, a **dummy SMS sender** is used during testing. Each OTP message is written to the API log and recorded in `notifications` (channel SMS, status SENT). The record holds no code and only a masked number. Admins can see these messages on the SMS outbox page.

## Answers for Phases 3-8 (28 Nov 2026)

The business answer is given as written; "Interpretation" is how it will be built. Follow-up answers of 28 Nov 2026 are included. Items marked **Confirm** or **still open** need an answer before that phase is finished.

| No. | Phase | Business answer | Interpretation / to clarify |
|---|---|---|---|
| 3 | 3 | Configurable: balance paid before check-in or at check-out. If not paid, mark it as a pending bill | Setting `balance_due_at` = BEFORE_CHECK_IN or AT_CHECK_OUT. An unpaid balance after the deadline gives payment state "pending bill" (instead of OVERDUE) |
| 12 | 3 | Lock the dates for ½ hour or until payment, whichever is earlier. A payment that arrives after the lock, when the dates are taken: **refund automatically** | Online-payment hold of 30 minutes (configurable), ended at once by payment. Late payment with dates taken: automatic full refund through Razorpay, recorded and notified (confirmed 29 Nov 2026: this system refund skips the D-29 admin approval) |
| D-26 | 3 | Balance can be paid offline as UPI or cash; configurable: both, or only one | Setting for the allowed offline methods: UPI, CASH, or both |
| D-27 | 3 | Invoice **at check-out only**; duplicate/reprint possible; GSTIN and legal name configurable by the admin | Tax invoice created at check-out with a sequential number; reprints are marked DUPLICATE; GSTIN, legal name and address are admin settings |
| D-40 | 3 | Razorpay | Razorpay behind the gateway interface. Fees are not stated (only needed for reconciliation reports) |
| 4 | 4 | No cancellation after check-in. Cancellation tiers configurable by the admin: **Full, 75%, 50%, 25%** | Up to 9 admin-set tiers (hours/days before check-in → refund %), seeded as 100 / 75 / 50 / 25%. Cancellation refused after check-in. The ₹1,000 advance stays non-refundable (A7.3) |
| 5 | 4 | Only the food is refunded; tiers above | Read together with item 4: the tier percentage applies to the booking amount; taxes, add-ons and gateway fees are not refunded. Food is refunded **in full** (confirmed 29 Nov 2026); the tier percentage applies to the room/booking amount |
| D-17g | 4 | Booking date | The date-change horizon is counted from the original booking date |
| D-17l | 4 | No: show a warning that no price exists, and let the admin add the price | A new night with no rate in the original price list blocks the change with a warning until the admin adds a rate |
| D-18 | 4 | Resort cancels: a fully paid booking is refunded according to configuration; advance only, no refund | As stated; refund percentage for fully paid bookings is a setting |
| D-29 | 4 | All refunds go for admin approval | Every refund needs Administrator approval. The refund order across several payments is still open (proposed: newest payment first) |
| D-20 | 5 | Store the ID copy; retention period set by the admin | Encrypted storage of the ID image, with automatic deletion after the configured days |
| D-21 | 5 | **Staff mark a no-show by hand**; the system only reminds them about late guests. No refund, as per the cancellation policy | Reminder list of guests not checked in after check-in time; staff action "Mark no-show" (frees the rooms); no refund |
| D-22 | 5 | Late check-out and early check-in depend on availability; the charge is an admin setting (confirmed 29 Nov 2026) | Allowed only if the room is free on the adjacent night; charges are settings (empty = not offered) |
| D-23 | 5 | Security deposit is admin-configurable | On/off and amount are settings; returned at check-out |
| 6 | 6 | Food is priced per person | Per-person price per meal option |
| 7 | 6 | Food deadline and late-change approval are admin-configurable | Settings |
| D-31 | 6 | Meals on arrival and departure days are admin-configurable | Settings |
| D-32 | 6 | No choice by the deadline = no food service | No meals are served |
| D-33 | 6 | One meal cannot be split across options | One option per meal per date |
| 11 | 7 | **Meta WhatsApp Cloud API**; the resort owner owns the number | Integrate the Meta Cloud API directly; number and Meta Business account registered to the owner |
| D-30 | 7 | The chatbot may not cancel | Cancellation requests are handed to staff |
| D-35 | 7 | English only; staff hours 10 AM to 6 PM for booking assistance; no limit on messages | Out-of-hours chats get an automatic reply and are queued for staff |
| D-36 | 7 | WhatsApp and email both included | Notifications go by WhatsApp and email |
| D-41 | 7 | Guests book on the web only; WhatsApp is for enquiries, and staff complete the booking | The chatbot does not create bookings |
| D-13 | 8 | Bookings work without issues: bulk and single, whole resort and single room | Acceptance tests cover these cases |
| D-14 | 8 | Agencies can book the whole resort and are **treated as ordinary customers** | No separate agency channel, rates or commission. OTA listings stay out of scope |
| D-34 | 8 | Discounts and promotions are included; the admin sets a maximum percentage for each discount | Create the conditional `discount_rules` table; max % per discount |
| D-37 | 8 | 30 minutes (**confirmed**: maximum data loss and recovery time) | RPO 30 min and RTO 30 min: database backups/WAL archiving at least every 30 minutes and a tested restore. Response-time and availability targets still not stated |
| D-38 | 8 | Guests **can book up to 120 days in advance** | Applied now: max_advance_booking_days = 120 (admin setting, tested). Note: D-38 originally asked how long personal data is kept; that retention period is **still open** |
| D-39 | 8 | Walk-in is a separate channel | Walk-in bookings are a separate channel |

## Build status

- Phase 3 (payments) built 29 Nov 2026 with items 12, 3, D-26, D-27, D-40 and D-29 as above. The automatic late-payment refund (item 12) is not held for Administrator approval. **Confirmed** 29 Nov 2026.
- Phase 4 (cancellation and date change) built 29 Nov 2026 with items 4, 5, D-17g, D-17l, D-18 and D-29. Refund order (most recent payment first) confirmed 29 Nov 2026.

## Answers of 29 Nov 2026 (third round)

- D-29: refunds across several payments take the most recent payment first. **Confirmed.**
- GST on the date-change fee: **keep it configurable**. Built as the setting "charge GST on service charges" (also covers early check-in and late check-out), using tax rules for SERVICE.
- D-22: the early check-in / late check-out charge is an **admin setting**.
- Phase 5 (operations) built 29 Nov 2026 with D-20, D-21, D-22 and D-23.
- Phase 6 (food) built 29 Nov 2026 with items 5, 6 and 7 and D-31, D-32 and D-33: per-person prices (fixed package and complimentary also possible); deadline = check-in time minus the set hours; after it, only an Administrator may change meals, with a reason, and only while "allow late meal changes" is on; a date change removes the meals of the old dates. Food GST is CGST 2.5% + SGST 2.5% (SAC 996331): **confirmed 29 Nov 2026**.
- Phase 7 (WhatsApp and notifications) built 29 Nov 2026 with item 11, D-30, D-35, D-36 and D-41: rule-based chatbot (prices only from the engines, approved answers, never cancels or promises exceptions), handover to staff with the reason, staff hours 10:00-18:00 as settings, opt-in before booking messages by WhatsApp (otherwise email), editable templates, reminders. The resort's Meta account is not connected yet: a simulator is used.

## Answer of 29 Nov 2026 (fourth round)

- D-38 (personal-data retention): **configurable by the administrator as a number of years and months** (for example 1 year 5 months). Built in Phase 8.
- Phase 8 built 29 Nov 2026 with D-13, D-14, D-34, D-37, D-38 (retention in years and months; test value 1 year 5 months) and D-39. Still open: response-time and availability targets (rest of D-37). Needs legal advice: invoices and audit records keep names after anonymisation (tax law / audit integrity), reporting of foreign nationals (A5.9), data-breach procedure (A20).

## Version 1.1 change requests (1 Dec 2026)

- CR-1: room types configured by the administrator (size, persons per room, number of rooms; a room takes its type's values when added and can then be set on its own). The whole property has a configurable type name ("Villa", "Resort", ...) and capacity (empty = the rooms' total). Existing rooms became type "Standard room".
- CR-2: **User access configuration** (replaces "Users, roles & permissions"): the administrator gives or takes away each menu for each staff user, on top of the role defaults. Menus come from one registry (`backend/app/menus.py`), so later menus appear automatically. Enforced by the API. User access configuration itself stays with administrators.
- CR-3: property details: name, address, GST and up to 9 UPI IDs (shown to guests paying the balance at the resort).
- CR-4: discount codes generated from a guest's mobile number (M + last 4 digits + 4 random characters), valid only for that number, with an expiry date; any promo code can have an expiry date and an optional mobile number. Expired codes give no discount.
- CR-5: availability is a monthly calendar (Monday to Sunday); clicking a date (or a free room on it) opens New phone booking for that date.

## Change requests of 4 Dec 2026

- CR-6: **room split is a configuration choice.** New setting "Rooms can be booked separately" (Resort configuration > Occupancy and guests), **off by default**: guests, staff and the WhatsApp chatbot then book the whole villa only. Switched on, rooms can be booked on their own or together (the 28 Nov decision). Existing bookings keep their rooms when re-priced (date or guest changes).
- CR-7: the **advance is a flat amount or a percentage** of the total payable (setting "Advance type": FLAT or PERCENT, value in ₹ or %). A percentage advance is rounded with the same rule as the total (nearest ₹10) and is never more than the total; it must be more than 0 and at most 100. The advance stays non-refundable.
- CR-8: guest ages are entered **one box per guest** (add / remove) on the Occupancy & ages page, the booking form (children's ages) and the change-guests box, instead of a comma-separated list.
- Second round (4 Dec 2026):
  - Resort configuration has a **Rooms and whole villa** panel next to the room-split setting: add rooms and set each room's capacity (guests) and guests included in the rate; set the whole villa's capacity.
  - **Total rent for the whole villa** per night is shown and editable in the same panel (Sunday–Thursday, Friday–Saturday and festival rents; these are the whole-property package rates, seeded at ₹11,000 / ₹14,000 / ₹18,000). If none is set, the villa's price is the sum of the room rates. A change keeps the old rent in the price history.
  - Form fields that share a row line up on every page, even when a label wraps onto two lines.
  - **UPI QR code** on the staff booking page: made from the **main UPI ID (the first one under Property details)** for the advance (held booking) or the amount due (confirmed), or another amount up to that. Staff can send it to the guest on WhatsApp as a picture with the amount, UPI ID and booking reference. WhatsApp allows this only within 24 hours of the guest's last message; otherwise staff send a payment link. When the guest has paid, staff record it under Offline payments. QR images are made with the `segno` library (added 4 Dec 2026 with the owner's approval).
