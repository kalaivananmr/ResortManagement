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

The business answer is given as written; "Interpretation" is how it will be built. Items marked **Clarify** need a short confirmation before that phase is finished.

| No. | Phase | Business answer | Interpretation / to clarify |
|---|---|---|---|
| 3 | 3 | Configurable: balance paid before check-in or at check-out. If not paid, mark it as a pending bill | Setting `balance_due_at` = BEFORE_CHECK_IN or AT_CHECK_OUT. An unpaid balance after the deadline gives payment state "pending bill" (instead of OVERDUE) |
| 12 | 3 | Once someone books, lock the dates for ½ hour or until payment is made, whichever is earlier | The hold for online payment becomes 30 minutes (configurable) and ends at once on payment. **Clarify:** a payment that arrives after the 30 minutes, when the dates are taken, still needs a rule (refund automatically or manual review?) |
| D-26 | 3 | Balance can be paid offline as UPI or cash; configurable: both, or only one | Setting for the allowed offline methods: UPI, CASH, or both |
| D-27 | 3 | Yes | Tax invoices will be issued. **Clarify:** invoice timing (at booking, at check-out?), GSTIN, legal name and address for the invoice |
| D-40 | 3 | Razorpay | Razorpay behind the gateway interface. Fees are not stated (only needed for reconciliation reports) |
| 4 | 4 | No cancellation once the guest has checked in | Cancellation is refused after check-in. **Clarify:** the tier ranges before check-in (e.g. 7+ days 100%, 3-7 days 50%, under 3 days 0%) |
| 5 | 4 | The refund includes only the food | **Clarify:** read as "food is refundable; taxes, add-ons and gateway fees are not". Is the room amount refundable under the tiers? |
| D-17g | 4 | Booking date | The date-change horizon is counted from the original booking date |
| D-17l | 4 | No: show a warning that no price exists, and let the admin add the price | A new night with no rate in the original price list blocks the change with a warning until the admin adds a rate |
| D-18 | 4 | Resort cancels: a fully paid booking is refunded according to configuration; advance only, no refund | As stated; refund percentage for fully paid bookings is a setting |
| D-29 | 4 | All refunds go for admin approval | Every refund needs Administrator approval. The refund order across several payments is still open (proposed: newest payment first) |
| D-20 | 5 | Store the ID copy; retention period set by the admin | Encrypted storage of the ID image, with automatic deletion after the configured days |
| D-21 | 5 | (no answer) | **Open:** what counts as a no-show, and the charge |
| D-22 | 5 | Late check-out and early check-in depend on availability | Allowed only if the room is free on the adjacent day. **Clarify:** charge amount (configurable?) |
| D-23 | 5 | Security deposit is admin-configurable | On/off and amount are settings; returned at check-out |
| 6 | 6 | Food is priced per person | Per-person price per meal option |
| 7 | 6 | Food deadline and late-change approval are admin-configurable | Settings |
| D-31 | 6 | Meals on arrival and departure days are admin-configurable | Settings |
| D-32 | 6 | No choice by the deadline = no food service | No meals are served |
| D-33 | 6 | One meal cannot be split across options | One option per meal per date |
| 11 | 7 | Yes | **Clarify:** which WhatsApp Business provider, and who owns the number |
| D-30 | 7 | The chatbot may not cancel | Cancellation requests are handed to staff |
| D-35 | 7 | English only; staff hours 10 AM to 6 PM for booking assistance; no limit on messages | Out-of-hours chats get an automatic reply and are queued for staff |
| D-36 | 7 | WhatsApp and email both included | Notifications go by WhatsApp and email |
| D-41 | 7 | Guests book on the web only; WhatsApp is for enquiries, and staff complete the booking | The chatbot does not create bookings |
| D-13 | 8 | Bookings work without issues: bulk and single, whole resort and single room | Acceptance tests cover these cases |
| D-14 | 8 | Agencies can book the whole resort | **Clarify:** is an agency a separate channel or account with its own rates or commission? |
| D-34 | 8 | Discounts and promotions are included; the admin sets a maximum percentage for each discount | Create the conditional `discount_rules` table; max % per discount |
| D-37 | 8 | 30 minutes | **Clarify:** read as maximum data loss (RPO) and recovery time (RTO) of 30 minutes. Response-time and availability targets are not stated |
| D-38 | 8 | 120 days in advance | **Clarify:** unclear. Is this "keep personal data 120 days after the stay", or "bookings can be made up to 120 days in advance"? |
| D-39 | 8 | Walk-in is a separate channel | Walk-in bookings are a separate channel |
