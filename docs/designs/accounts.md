# Accounts: income, expenses, monthly profit or loss, financial-year summary

Status: approved for build, 10 Dec 2026, after one fresh-reviewer pass (Elephant-Goldfish method: draft, then a
reviewer without the conversation checks it against the code, then the gaps are fixed). Asked for by the resort
owner. Keep it simple and crisp.

## Goal
One "Accounts" page where the owner and the accountant can see:
1. the money received from guests (rent) each month;
2. the money spent each month, entered under a few fixed heads;
3. the net profit or loss of each month;
4. a summary for the Indian financial year (1 April to 31 March) for income tax, downloadable for the accountant.

Not a double-entry ledger. No year closing, depreciation, GST returns, TDS, bank balances or accrual accounting.

## Income (computed from bookings, never typed in)
Cash basis: money counts in the month it was received. Every date is the **India date**:
`(timestamp AT TIME ZONE resort.timezone)::date`, because database sessions run in UTC (reviewer finding).

- **Received**: booking payments counted as paid, the same statuses the booking's "paid" amount uses
  (SUCCESS, PARTIALLY_REFUNDED, REFUNDED, DISPUTED), dated by `verified_at`. Offline cash/UPI counts when a second
  person verified it (`verified_at`), not when it was taken; cash taken on 31 March and verified on 1 April falls in
  the next year. Split into **cash** (method CASH) and **digital** (everything else); the split matters for the
  presumptive-tax rates (section 44AD).
- **Not yet counted** (warning on the month view): payments waiting for review (NEEDS_REVIEW, gateway amount
  mismatch) or for offline verification (PENDING), with their count and amount.
- **Refunds paid**: refunds that succeeded, dated by `refunds.updated_at` (set when they succeed, never changed after).
- **GST (estimated)**: the GST inside money received is not income. Share of a payment or refund =
  amount × booking.tax_amount ÷ booking.total_amount (0 when the total is 0). A booking's total can change later
  (date change, extras), so a past month's figure can shift slightly; it is labelled *estimated*. The GST return is
  filed from the existing **GST summary** report (invoices and credit notes), not from this page.
- **Security deposits are not income** (held and returned). A **deduction kept** from a returned deposit counts as
  other income, dated by `returned_at`.

**Turnover (gross receipts excl. GST)** = Received − Refunds − GST + Deposit deductions kept.

All guest money must go through bookings (a payment link, online payment or a recorded offline payment); there is
no separate "other income" entry. "Rent" includes food and extra-guest charges billed on the booking.

## Expenses (entered)
Table `expenses`: `resort_id`, `expense_date` (date paid, not in the future), `category`, `amount` (> 0, includes
any GST paid; input tax credit is not tracked), `paid_to`, `payment_mode` (CASH, UPI, BANK, CARD, CHEQUE),
`bill_reference`, `note`, created by/at, and void fields (`voided_at`, `voided_by_user_id`, `void_reason`).

Heads: Electricity (EB), Maintenance, Food, Grocery, Salary, Bank & gateway charges, Other expenses (needs a note),
and **Asset purchase** (AC, furniture, pump…), which is listed separately and **not** taken off profit — the
accountant handles depreciation.

Mistakes: **void** the entry with a reason and enter it again. No editing, no deleting, no un-voiding. Adding and
voiding are written to the audit log. The database user gets SELECT, INSERT and UPDATE of the void columns only.

Warning (section 40A(3)): cash paid to one payee on one day above ₹10,000 is flagged when saved and in the month list.

## Reports
- **Month view**: income lines (received cash, received digital, refunds, GST, deposit deductions, turnover),
  the not-yet-counted warning, expenses by head, total expenses, **net profit / loss** (turnover − expenses other
  than asset purchases), asset purchases shown below, and the month's entries (voided ones struck through).
- **Financial-year view** (FY 2026-27 = 1 Apr 2026 – 31 Mar 2027): one row per month, columns as above, totals row.
  CSV download for Excel. The FY defaults to the current one.

## Access
New menu "Accounts" (group Payments), permission `accounts.manage`, given to the Accountant and Administrator roles;
the Administrator can give the page to others on User access configuration. One permission covers viewing and
entering: whoever enters bills also sees profit (decided to keep it simple).
