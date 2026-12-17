"""Seed reference and test data for a Phase 1 environment.

    python -m app.seed            # idempotent: creates missing rows only
    python -m app.seed --reset    # TEST ENVIRONMENTS ONLY: wipes Phase 1 data first

Runs as the migration role. Configuration values marked TEST DATA are
placeholders for a test environment, not business decisions; values for open
decisions are left NULL (feature off) as required by spec C2.
"""
import sys
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, text

from app.config import settings

ROLES = {
    "GUEST": "Guest (customer)",
    "RESERVATIONS": "Resort employee - Reservations",
    "FRONT_DESK": "Resort employee - Front desk",
    "ACCOUNTS": "Resort employee - Accounts",
    "ADMIN": "Administrator",
}

GUEST_PERMS = ["booking.create_first", "booking.view_own", "booking.request_change", "payment.pay",
               "terms.accept", "occupancy.check"]
EMPLOYEE_PERMS = ["occupancy.check", "terms.accept", "booking.create_on_behalf", "booking.view_all",
                  "booking.amend", "booking.cancel_on_behalf", "booking.resort_cancel", "booking.check_in_out",
                  "date_block.manage", "payment_link.manage", "payment.record_offline",
                  "payment.verify_offline", "refund.process",
                  "enquiry.manage", "reports.view", "discount.manual"]
ADMIN_ONLY = ["booking.change_dates", "config.manage", "terms.manage", "users.manage", "audit.view",
              "refund.approve",   # D-29 (decided): every refund needs Administrator approval
              "food.override_deadline",   # item 7: late food changes are approved by an Administrator
              "privacy.manage", "discount.manage", "system.health"]   # Phase 8

ROLE_PERMS = {
    "GUEST": GUEST_PERMS,
    "RESERVATIONS": EMPLOYEE_PERMS,
    "FRONT_DESK": EMPLOYEE_PERMS + ["invoice.issue", "id_document.view"],
    "ACCOUNTS": EMPLOYEE_PERMS + ["invoice.issue", "finance.reconcile", "accounts.manage"],
    "ADMIN": EMPLOYEE_PERMS + ADMIN_ONLY + ["invoice.issue", "finance.reconcile", "accounts.manage", "expenses.enter",
                                            "checkin.override",
                                            "id_document.view"],
}

CONFIG_V1 = dict(
    effective_from=date(2026, 11, 1),
    check_in_time=time(12, 0), check_out_time=time(11, 0),          # A2 (decided)
    max_total_guests=12, max_adults=10, max_children=6,              # TEST DATA (admin-set)
    advance_amount=Decimal("1000.00"),                               # A3 #4 initial value
    advance_type="FLAT",                                             # CR-7: FLAT (₹) or PERCENT of the total
    rooms_bookable_separately=False,                                 # CR-6 (4 Dec 2026): whole villa only
    hold_duration_minutes=30,                                        # Decided 28 Nov 2026 (item 12): 30 min
    food_selection_cutoff_hours=24,                                  # TEST DATA (open item 7)
    child_max_age=12,                                                # A4 (decided)
    min_nights=1, max_nights=14,                                     # TEST DATA (A5.8 admin-set)
    max_advance_booking_days=120,                                    # Decided 28 Nov 2026 (D-38 answer)
    same_day_booking_cutoff=time(18, 0),                             # TEST DATA
    max_active_holds_per_customer=1,                                 # A5.10 proposed default
    payment_link_validity_minutes=60,                                # TEST DATA (15..1440)
    date_change_fee_type="FIXED", date_change_fee_value=Decimal("500"),             # TEST DATA (D-17a admin-set)
    refund_lower_date_change_cost=False, date_change_rate_basis="ORIGINAL_RATE_CARD",
    visitor_hours_start=time(9, 0), visitor_hours_end=time(20, 0),   # A5.12 examples
    quiet_hours_start=time(22, 0), quiet_hours_end=time(7, 0),
    pool_hours_start=time(7, 0), pool_hours_end=time(20, 0),
    pool_child_supervision_age=12, smoking_cleaning_fee=Decimal("3000.00"),
    outside_alcohol_policy="PRIVATE_ROOMS_ONLY", pet_policy="NOT_PERMITTED",
    # Phase 2 decisions of 28 Nov 2026 (docs/decisions.md):
    rounding_rule="NEAREST_10",                                      # D-28 decided: nearest Rs 10
    children_count_in_standard=True, free_child_max_age=5,           # TEST DATA (item 9 admin-set)
    quote_validity_minutes=30, otp_validity_minutes=5, otp_max_attempts=5,
    otp_requests_per_mobile_per_hour=5, otp_requests_per_ip_per_hour=50,
    holds_per_customer_per_day=5, holds_per_ip_per_hour=50,          # TEST DATA (A5.10 admin-set)
    # Phase 3 decisions of 28 Nov 2026:
    balance_deadline_type="DAYS_BEFORE_CHECKIN", balance_deadline_value=1,   # item 3: TEST DATA choice
    offline_balance_methods="UPI_CASH",                              # D-26: TEST DATA choice (UPI and cash)
    # Phase 4 (TEST DATA choices on top of the decisions of 28-29 Nov 2026):
    max_date_changes=2, date_change_horizon_value=6, date_change_horizon_unit="MONTHS",   # D-17g: from booking date
    resort_cancel_refund_percent=Decimal("100"),                                       # D-18: fully paid -> 100 %
    # Phase 5 (TEST DATA values for settings the business made configurable on 28-29 Nov 2026):
    service_charges_taxable=False,                         # GST on change fee / early / late charges: off
    early_checkin_charge=Decimal("1000"), late_checkout_charge=Decimal("1000"),          # D-22
    security_deposit_amount=Decimal("2000"),                                           # D-23
    id_copy_retention_days=30, late_arrival_alert_hours=2,                             # D-20, D-21
    food_late_change_allowed=True,                                                     # item 7 (admin-set)
    staff_hours_start=time(10, 0), staff_hours_end=time(18, 0),                        # D-35 (decided)
    chatbot_enabled=True, chatbot_unanswered_limit=2,                                  # TEST DATA
    personal_data_retention_years=1, personal_data_retention_months=5,                 # D-38: TEST DATA (1 y 5 m)
    manual_discount_max_percent=Decimal("10"),                                         # D-34: TEST DATA
    # CR-8 corporate package: the agreed rate; offered only when the administrator switches it on
    corporate_rate_per_person=Decimal("1800"), corporate_check_in_time=time(9, 0), corporate_check_out_time=time(18, 0),
    corporate_alcohol_policy="NOT_PERMITTED",
    # standard_guest_count NULL = sum of the rooms' standard counts.
)

# ---- Phase 2 TEST DATA: rooms and price list (admin-set; values are examples, not decisions) ----
ROOMS = [  # code, name, max guests, standard guests
    ("R1", "Room 1", 4, 2),
    ("R2", "Room 2", 4, 2),
    ("R3", "Room 3", 4, 2),
]
PRICE_FROM = date(2026, 11, 1)
PRICE_RECORDED = datetime(2026, 11, 1, tzinfo=timezone.utc)
FESTIVAL = ("FESTIVAL", "Christmas & New Year", date(2026, 12, 24), date(2027, 1, 1))
ROOM_RATES = [  # rule name, type, priority, rate, min nights
    ("Room weekday", "WEEKDAY", 10, "4000", None),
    ("Room weekend", "WEEKEND", 20, "5000", None),
    ("Room festival", "SPECIAL_DATE", 50, "6500", 2),
]
WHOLE_RATES = [
    ("Whole resort weekday", "WEEKDAY", 10, "11000", None),
    ("Whole resort weekend", "WEEKEND", 20, "14000", None),
    ("Whole resort festival", "SPECIAL_DATE", 50, "18000", 2),
]
GUEST_CHARGES = [("Extra adult per night", "ADULT", "750"), ("Extra child per night", "CHILD", "350")]
# GST on accommodation by value per room per night (to be confirmed by the accountant, open item 8).
TAXES = [  # name, rate, band min, band max
    ("CGST", "2.5", "0", "7500"), ("SGST", "2.5", "0", "7500"),
    ("CGST", "9", "7500.01", None), ("SGST", "9", "7500.01", None),
]

CORPORATE_TERMS_V1 = """Corporate package - terms and conditions

1. The corporate package is a day outing. The whole {{resort_name}} is reserved for your group on the booked day, from {{corporate_check_in_time}} to {{corporate_check_out_time}}. There is no overnight stay.
2. The price is {{corporate_rate_per_person}} per person for the day, food included, plus applicable taxes.
3. The booking is for at least {{corporate_min_persons}} and at most {{corporate_max_persons}} persons.
4. Alcohol: {{corporate_alcohol_rule}}
5. The group leader is responsible for the conduct of the group and for any damage to the property.
6. Payments, cancellations and refunds follow the resort's booking terms.
"""   # same text as migration 0017 (CR-8)

TERMS_V1 = """# Terms and Conditions - {{resort_name}} (DRAFT v1)

*Placeholder text for the test environment. The final wording is to be supplied by the business.*

1. The villa is booked as a whole. Check-in is from {{check_in_time}} and check-out is by {{check_out_time}}.
2. A booking is confirmed only after the payment is verified by the resort.
3. The advance payment is non-refundable. Cancellations follow the cancellation policy shown at booking.
4. Guests must follow the house rules.
"""

PRIVACY_V1 = """# Privacy Notice - {{resort_name}} (DRAFT v1)

*Placeholder text for the test environment, to be confirmed with legal advice (A20, DPDP Act 2023).*

We collect your name, mobile number, email and guest details only to manage your booking and meet legal
obligations. You can ask to see, correct or delete your data by contacting the resort.
"""


ACCOUNT_CATEGORIES = [   # (kind, code, label, counts in profit, needs a note, order); same as migration 0023
    ("EXPENSE", "EB", "Electricity (EB)", True, False, 10), ("EXPENSE", "MAINTENANCE", "Maintenance", True, False, 20),
    ("EXPENSE", "FOOD", "Food", True, False, 30), ("EXPENSE", "GROCERY", "Grocery", True, False, 40),
    ("EXPENSE", "SALARY", "Salary", True, False, 50), ("EXPENSE", "BANK_CHARGES", "Bank & gateway charges", True, False, 60),
    ("EXPENSE", "OTHER", "Other expenses", True, True, 90), ("EXPENSE", "ASSET", "Asset purchase", False, True, 95),
    ("INCOME", "OTHER", "Other income", True, True, 90),
]


def _main(reset: bool) -> None:
    eng = create_engine(settings.migration_database_url)
    with eng.begin() as c:
        c.execute(text("SET search_path TO resort_app, public"))
        if reset:
            c.execute(text("TRUNCATE audit_logs, terms_versions, resort_configuration, user_roles, users, "
                           "role_permissions, roles, payment_webhook_events, resorts RESTART IDENTITY CASCADE"))
        rid = c.execute(text("SELECT id FROM resorts WHERE code = :c"), {"c": settings.resort_code}).scalar()
        if rid is None:
            rid = c.execute(text("INSERT INTO resorts (name, code, timezone, property_type) VALUES "
                                 "('Lakshmi Resort', :c, 'Asia/Kolkata', 'Villa') RETURNING id"),
                            {"c": settings.resort_code}).scalar()
        for code, name in ROLES.items():
            c.execute(text("INSERT INTO roles (resort_id, role_code, role_name) VALUES (:r, :c, :n) "
                           "ON CONFLICT (resort_id, role_code) DO NOTHING"), {"r": rid, "c": code, "n": name})
            for p in ROLE_PERMS[code]:
                c.execute(text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.resort_id = :r AND r.role_code = :c AND p.permission_code = :p "
                    "ON CONFLICT DO NOTHING"), {"r": rid, "c": code, "p": p})
        # 11 Dec 2026: heads of expense and of other income (the administrator adds and removes them later).
        for kind, code, label, in_profit, needs_note, order in ACCOUNT_CATEGORIES:
            c.execute(text("INSERT INTO account_categories (resort_id, kind, code, label, in_profit, needs_note, "
                           "sort_order) VALUES (:r, :k, :c, :l, :p, :n, :o) ON CONFLICT DO NOTHING"),
                      {"r": rid, "k": kind, "c": code, "l": label, "p": in_profit, "n": needs_note, "o": order})
        if not c.execute(text("SELECT 1 FROM resort_configuration WHERE resort_id = :r"), {"r": rid}).first():
            cols = ", ".join(CONFIG_V1)
            vals = ", ".join(f":{k}" for k in CONFIG_V1)
            c.execute(text(f"INSERT INTO resort_configuration (resort_id, {cols}) VALUES (:resort_id, {vals})"),
                      {"resort_id": rid, **CONFIG_V1})
        house_rules = (Path(__file__).parent / "seed_data" / "house_rules_v1.md").read_text(encoding="utf-8")
        eff = datetime(2026, 11, 1, tzinfo=timezone.utc)
        for doc, content in (("TERMS", TERMS_V1), ("HOUSE_RULES", house_rules), ("PRIVACY_NOTICE", PRIVACY_V1),
                             ("CORPORATE_TERMS", CORPORATE_TERMS_V1)):
            c.execute(text("INSERT INTO terms_versions (resort_id, document_type, version_label, content, "
                           "effective_from) VALUES (:r, :d, 'v1', :t, :e) "
                           "ON CONFLICT (resort_id, document_type, version_label) DO NOTHING"),
                      {"r": rid, "d": doc, "t": content, "e": eff})
        seed_phase2(c, rid)
        seed_phase3(c, rid)
        seed_phase6(c, rid)
        seed_phase7(c, rid)
        seed_phase8(c, rid)
        c.execute(text("INSERT INTO audit_logs (resort_id, entity_name, entity_id, action, after_data) "
                       "VALUES (:r, 'system', 'seed', 'SEED', CAST(:a AS jsonb))"),
                  {"r": rid, "a": '{"note": "Phase 1-8 seed data loaded", "reset": %s}' % str(reset).lower()})
    print(f"Seed complete for resort {settings.resort_code} (reset={reset})")


# ---- Phase 3 TEST DATA: GST details (D-27, admin-set) and a cancellation policy (Phase 4 manages it) ----
GST = dict(legal_name="Lakshmi Resort Test Private Limited", gstin="33ABCDE1234F1Z5",
           billing_address="No. 1 Test Road, Test Village, Tamil Nadu 600001", state_name="Tamil Nadu",
           invoice_prefix="LR")
POLICY_TIERS = [  # tier, min hours, max hours, refund %  (item 4: tiers admin-set; 100/75/50/25)
    (1, 168, None, 100), (2, 72, 168, 75), (3, 24, 72, 50), (4, 0, 24, 25)]


def seed_phase3(c, rid: int) -> None:
    if settings.seed_sample_data:   # production: the administrator enters the real GST details
        c.execute(text("UPDATE resorts SET legal_name = :legal_name, gstin = :gstin, billing_address = :billing_address, "
                       "state_name = :state_name, invoice_prefix = :invoice_prefix WHERE id = :r AND gstin IS NULL"),
                  {**GST, "r": rid})
    if c.execute(text("SELECT 1 FROM cancellation_policies WHERE resort_id = :r"), {"r": rid}).first():
        return
    name = "Standard cancellation policy" + (" (test data)" if settings.seed_sample_data else "")
    pid = c.execute(text("INSERT INTO cancellation_policies (resort_id, policy_name, effective_from) VALUES "
                         "(:r, :n, DATE '2026-11-01') RETURNING id"), {"r": rid, "n": name}).scalar()
    for n, lo, hi, pct in POLICY_TIERS:
        c.execute(text("INSERT INTO cancellation_policy_tiers (policy_id, tier_number, min_hours_before_checkin, "
                       "max_hours_before_checkin, refund_percentage, applies_to) VALUES (:p, :n, :lo, :hi, :pct, 'BOTH')"),
                  {"p": pid, "n": n, "lo": lo, "hi": hi, "pct": pct})


# ---- Phase 6 TEST DATA: menus (A8.1 examples), per-person prices (item 6), food tax (accountant to confirm) ----
FOOD = {  # meal: (display name, served on arrival day, served on departure day, [(option, price per person)])
    "BREAKFAST": ("Breakfast", False, True, [("South Indian", "250"), ("North Indian", "250"), ("Continental", "300")]),
    "LUNCH": ("Lunch", True, False, [("South Indian Meals", "450"), ("North Indian Meals", "450"), ("Variety Rice", "350")]),
    "DINNER": ("Dinner", True, False, [("South Indian", "450"), ("North Indian", "450"), ("Special Dinner", "750")]),
}


def seed_phase6(c, rid: int) -> None:
    if c.execute(text("SELECT 1 FROM food_meals WHERE resort_id = :r"), {"r": rid}).first():
        return
    for meal_type, (name, arrival, departure, options) in FOOD.items():
        mid = c.execute(text("INSERT INTO food_meals (resort_id, meal_type, display_name, available_on_arrival_day, "
                             "available_on_departure_day) VALUES (:r, CAST(:t AS meal_type), :n, :a, :d) RETURNING id"),
                        {"r": rid, "t": meal_type, "n": name, "a": arrival, "d": departure}).scalar()
        for n, (opt, price) in enumerate(options, start=1):
            oid = c.execute(text("INSERT INTO food_menu_options (meal_id, option_number, option_name) "
                                 "VALUES (:m, :n, :o) RETURNING id"), {"m": mid, "n": n, "o": opt}).scalar()
            c.execute(text("INSERT INTO food_pricing_rules (menu_option_id, pricing_type, amount, valid_from, recorded_at) "
                           "VALUES (:o, 'PER_PERSON', :a, :f, :rec)"),
                      {"o": oid, "a": Decimal(price), "f": PRICE_FROM, "rec": PRICE_RECORDED})
    for name, rate in (("CGST", "2.5"), ("SGST", "2.5")):
        c.execute(text("INSERT INTO tax_rules (resort_id, tax_name, tax_rate, calculation_mode, applies_to, valid_from, "
                       "sac_code) VALUES (:r, :n, :t, 'EXCLUSIVE', 'FOOD', :f, '996331')"),
                  {"r": rid, "n": name, "t": Decimal(rate), "f": PRICE_FROM})


# ---- Phase 7 TEST DATA: message templates (B6.12.10) and approved chatbot answers (A12.3; sample wording) ----
EVENTS = {  # event code: description
    "BOOKING_CONFIRMED": "Booking confirmed", "PAYMENT_RECEIVED": "Payment receipt", "PAYMENT_LINK": "Payment link",
    "BOOKING_CANCELLED": "Booking cancelled and refund amount", "DATE_CHANGED": "Booking dates changed",
    "REFUND_PROCESSED": "Refund processed", "LATE_PAYMENT_REFUND": "Late payment refunded automatically",
    "NO_SHOW": "Marked as a no-show", "BALANCE_REMINDER": "Balance due reminder", "BALANCE_OVERDUE": "Balance overdue",
    "FOOD_REMINDER": "Food selection reminder before the deadline", "PRE_ARRIVAL": "Pre-arrival information",
    "BOOKING_RULES": "Rules and regulations (PDF) sent with the booking confirmation",
    "STAY_BILL": "The bill of the stay (invoice PDF) sent at check-out",
    "PAYMENT_CHECK": "To the resort's WhatsApp number: has this UPI payment reached the bank account? Buttons Yes / No",
    "PAYMENT_NOT_RECEIVED": "To the guest: the payment was not found in the bank account",
}
BOT_DESCRIPTIONS = {
    "BOT_WELCOME": "Chatbot: greeting and what it can do", "BOT_HELP": "Chatbot: message not understood",
    "BOT_ASK_DETAILS": "Chatbot: asks for missing dates or guests", "BOT_ASK_CHILD_AGES": "Chatbot: asks for children's ages",
    "BOT_HANDOVER_IN_HOURS": "Chatbot: handover during staff hours",
    "BOT_HANDOVER_OUT_OF_HOURS": "Chatbot: handover outside staff hours (D-35)",
    "BOT_NO_CANCEL": "Chatbot: cannot cancel (D-30)", "BOT_EXCEPTION": "Chatbot: no discounts, refunds or exceptions",
    "BOT_OPT_IN_CONFIRMED": "Chatbot: WhatsApp opt-in recorded", "BOT_OPT_OUT_CONFIRMED": "Chatbot: WhatsApp opt-out recorded",
    "BOT_NON_TEXT": "Chatbot: photo, voice or other non-text message",
    "BOT_BOOKING_FORM": "Chatbot: sends the booking form (dates on a calendar, adults, children and ages)",
}
ARTICLES = [  # topic, keywords, approved answer (no prices: prices come only from the pricing engine)
    ("Check-in and check-out times", "check-in, check in, checkin, check-out, check out, checkout, arrival time, timing",
     "Check-in is from 12:00 noon and check-out is by 11:00 AM. Early check-in and late check-out depend on availability "
     "and may carry a charge; our team will confirm. Please bring a government photo ID for every adult."),
    ("Directions", "directions, direction, location, address, how to reach, map, where are you, located",
     "Lakshmi Resort, No. 1 Test Road, Test Village, Tamil Nadu 600001 (test address). Map: "
     "https://maps.google.com/?q=Lakshmi+Resort . The nearest railway station is Test Junction, 12 km away; taxis are available."),
    ("Facilities", "facilities, facility, pool, swimming, wifi, wi-fi, parking, amenities, garden",
     "The villa is booked as a whole, with a swimming pool (open 7:00 AM to 8:00 PM; children under 12 must be "
     "supervised), free Wi-Fi, parking and a garden."),
    ("Food", "food, meal, meals, breakfast, lunch, dinner, menu, restaurant, vegetarian, kitchen",
     "We serve breakfast, lunch and dinner from our own kitchen, with South Indian, North Indian and other options. "
     "You choose the meals for each day when you book on our website; meal choices close 24 hours before check-in. "
     "Meal prices are shown with your booking."),
    ("Cancellation policy", "cancellation policy, cancel policy, refund policy, refunds, cancellation",
     "The refund depends on how early you cancel: 7 days or more before check-in, 100 percent of the refundable amount; "
     "3 to 7 days, 75 percent; 1 to 3 days, 50 percent; less than 24 hours, 25 percent. The advance is non-refundable "
     "and food is refunded in full. Bookings cannot be cancelled after check-in. Reply STAFF if you want to cancel."),
    ("Payment", "payment, pay, upi, card, advance, balance, net banking",
     "You pay online by card, UPI or net banking. A non-refundable advance confirms the booking; the balance is due one "
     "day before check-in, or you can pay it at the resort by UPI or cash."),
    ("Pets", "pet, pets, dog, dogs, cat", "Pets are not permitted at the resort."),
    ("Alcohol and smoking", "alcohol, drinks, liquor, beer, smoking, smoke, cigarette",
     "Outside alcohol is allowed in private rooms only. Smoking is not allowed indoors; a cleaning fee applies."),
    ("Visitors and house rules", "visitor, visitors, quiet hours, house rules, rules, music, party",
     "Visitors are welcome from 9:00 AM to 8:00 PM. Quiet hours are 10:00 PM to 7:00 AM. The full house rules are "
     "shown when you book."),
]


def seed_phase7(c, rid: int) -> None:
    if c.execute(text("SELECT 1 FROM notification_templates WHERE resort_id = :r"), {"r": rid}).first():
        return
    from app.services.chatbot import BOT_TEXTS
    ins = text("INSERT INTO notification_templates (resort_id, event_code, channel, provider_template_name, body, "
               "description) VALUES (:r, :e, :ch, :p, :b, :d)")
    for ev, desc in EVENTS.items():
        c.execute(ins, {"r": rid, "e": ev, "ch": "WHATSAPP", "p": f"{ev.lower()}_v1", "d": desc,
                        "b": "{details}" if ev == "PAYMENT_CHECK" else "Hello {guest_name},\n{details}"})
        c.execute(ins, {"r": rid, "e": ev, "ch": "EMAIL", "p": None, "d": desc,
                        "b": "Dear {guest_name},\n\n{details}\n\nWith regards,\n{resort}"})
    for code, body in BOT_TEXTS.items():
        c.execute(ins, {"r": rid, "e": code, "ch": "WHATSAPP", "p": None, "b": body, "d": BOT_DESCRIPTIONS[code]})
    for n, (topic, kw, answer) in enumerate(ARTICLES, start=1):
        c.execute(text("INSERT INTO chatbot_knowledge_articles (resort_id, topic, keywords, approved_answer, sort_order) "
                       "VALUES (:r, :t, :k, :a, :n)"), {"r": rid, "t": topic, "k": kw, "a": answer, "n": n * 10})



# ---- Phase 8 TEST DATA: discounts (D-34: a maximum percentage per discount, set by the administrator) ----
DISCOUNTS = [  # name, kind, code, type, value, max %, min nights, active
    ("Welcome offer", "PROMO_CODE", "WELCOME10", "PERCENT", "10", "10", None, True),
    ("Flat 500 off", "PROMO_CODE", "FLAT500", "FIXED", "500", "15", 2, True),
    ("Long stay (5+ nights)", "AUTOMATIC", None, "PERCENT", "8", "8", 5, False),     # off until switched on
]


def seed_phase8(c, rid: int) -> None:
    if not settings.seed_sample_data:   # production: no sample promo codes (WELCOME10, FLAT500)
        return
    if c.execute(text("SELECT 1 FROM discount_rules WHERE resort_id = :r"), {"r": rid}).first():
        return
    for name, kind, code, typ, val, cap, mn, active in DISCOUNTS:
        c.execute(text("INSERT INTO discount_rules (resort_id, rule_name, kind, code, discount_type, value, max_percent, "
                       "min_nights, valid_from, is_active) VALUES (:r, :n, :k, :c, :t, :v, :cap, :mn, :f, :a)"),
                  {"r": rid, "n": name, "k": kind, "c": code, "t": typ, "v": Decimal(val), "cap": Decimal(cap),
                   "mn": mn, "f": PRICE_FROM, "a": active})


def seed_phase2(c, rid: int) -> None:
    """Rooms, price list, extra-guest charges and taxes (created only if missing)."""
    if c.execute(text("SELECT 1 FROM rooms WHERE resort_id = :r"), {"r": rid}).first():
        return
    room_ids = []
    # CR-1: every room has a type (TEST DATA: one "Standard room" type of 250 sq ft for 4 persons).
    type_id = c.execute(text(
        "INSERT INTO room_types (resort_id, type_name, size_sqft, max_guests, standard_guest_count) "
        "VALUES (:r, 'Standard room', 250, 4, 2) RETURNING id"), {"r": rid}).scalar()
    for i, (code, name, mx, std) in enumerate(ROOMS, start=1):
        room_ids.append(c.execute(text(
            "INSERT INTO rooms (resort_id, room_code, room_name, max_guests, standard_guest_count, sort_order, "
            "room_type_id, size_sqft) VALUES (:r, :c, :n, :m, :s, :o, :t, 250) RETURNING id"),
            {"r": rid, "c": code, "n": name, "m": mx, "s": std, "o": i, "t": type_id}).scalar())
    sd = c.execute(text("INSERT INTO special_dates (resort_id, date_type, label, start_date, end_date, recorded_at) "
                        "VALUES (:r, :t, :l, :a, :b, :rec) RETURNING id"),
                   {"r": rid, "t": FESTIVAL[0], "l": FESTIVAL[1], "a": FESTIVAL[2], "b": FESTIVAL[3],
                    "rec": PRICE_RECORDED}).scalar()
    ins = text("INSERT INTO pricing_rules (resort_id, rule_name, rule_type, priority, valid_from, nightly_rate, "
               "special_date_id, min_nights, room_id, recorded_at) VALUES (:r, :n, :t, :p, :f, :rate, :sd, :mn, "
               ":room, :rec)")
    for room_id, (_code, name, _mx, _std) in zip(room_ids, ROOMS):
        for rn, rt, pr, rate, mn in ROOM_RATES:
            c.execute(ins, {"r": rid, "n": rn.replace("Room", name), "t": rt, "p": pr, "f": PRICE_FROM,
                            "rate": Decimal(rate), "sd": sd if rt == "SPECIAL_DATE" else None, "mn": mn,
                            "room": room_id, "rec": PRICE_RECORDED})
    for rn, rt, pr, rate, mn in WHOLE_RATES:
        c.execute(ins, {"r": rid, "n": rn, "t": rt, "p": pr, "f": PRICE_FROM, "rate": Decimal(rate),
                        "sd": sd if rt == "SPECIAL_DATE" else None, "mn": mn, "room": None, "rec": PRICE_RECORDED})
    for rn, gt, amt in GUEST_CHARGES:
        c.execute(text("INSERT INTO guest_charge_rules (resort_id, rule_name, guest_type, charge_per_guest, "
                       "valid_from, recorded_at) VALUES (:r, :n, :g, :a, :f, :rec)"),
                  {"r": rid, "n": rn, "g": gt, "a": Decimal(amt), "f": PRICE_FROM, "rec": PRICE_RECORDED})
    for name, rate, lo, hi in TAXES:
        c.execute(text("INSERT INTO tax_rules (resort_id, tax_name, tax_rate, calculation_mode, applies_to, "
                       "valid_from, taxable_value_min, taxable_value_max, sac_code) VALUES "
                       "(:r, :n, :rate, 'EXCLUSIVE', 'ALL', :f, :lo, :hi, '996311')"),
                  {"r": rid, "n": name, "rate": Decimal(rate), "f": PRICE_FROM, "lo": Decimal(lo),
                   "hi": Decimal(hi) if hi else None})


def main(reset: bool) -> None:
    """A reset truncates tables the running API's background jobs also touch; if PostgreSQL picks the
    reset as a deadlock victim, try again (the whole reset is one transaction, so nothing is half-done)."""
    import time
    from sqlalchemy.exc import OperationalError
    for attempt in range(5):
        try:
            return _main(reset)
        except OperationalError as exc:
            if "deadlock detected" not in str(exc) or attempt == 4:
                raise
            time.sleep(1 + attempt)


if __name__ == "__main__":
    main(reset="--reset" in sys.argv)
