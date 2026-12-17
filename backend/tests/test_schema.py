"""Database-level tests: schema conformance with the specification and the
constraints that hold even if application code is wrong (B3.4, B6, B10)."""
import re
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

SPEC_SQL = Path(__file__).resolve().parents[2] / "Resort_booking_schema_consolidated.sql"


def _spec_tables() -> dict[str, set[str]]:
    sql = SPEC_SQL.read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"CREATE TABLE resort_app\.(\w+) \((.*?)\n\);", sql, re.S):
        cols = set()
        for line in m.group(2).split("\n"):
            line = line.strip()
            if line and not line.startswith("CONSTRAINT"):
                cols.add(line.split()[0])
        out[m.group(1)] = cols
    return out


# Additions approved after the specification (decisions of 28 Nov 2026, docs/decisions.md;
# migration 0006). The test fails if the schema drifts in any other way.
PHASE2_TABLES = {
    "rooms": {"id", "resort_id", "room_code", "room_name", "max_guests", "standard_guest_count", "sort_order",
              "is_active", "created_at", "updated_at", "room_type_id", "size_sqft"},   # v1.1 CR-1
    "allocation_rooms": {"allocation_id", "room_id", "stay_dates", "status"},
    "otp_challenges": {"id", "resort_id", "mobile_e164", "code_hash", "delivery_channel", "requested_ip",
                       "attempts", "max_attempts", "expires_at", "verified_at", "created_at"},
    # Phase 3 (migration 0008)
    "payment_webhook_events": {"id", "provider", "event_id", "event_type", "signature_valid", "outcome", "payload",
                               "received_at"},
    "reconciliation_runs": {"id", "resort_id", "settlement_date", "triggered_by_user_id", "fixed_count",
                            "open_count", "summary", "started_at", "finished_at"},
    # Phase 8 (migration 0013): D-34 discounts, D-38 retention runs, backups (D-37), security events (DB-026)
    "discount_rules": {"id", "resort_id", "code", "discount_type", "value", "valid_from", "valid_to", "max_uses",
                       "is_active", "rule_name", "kind", "max_percent", "min_nights", "created_by_user_id",
                       "created_at", "updated_at",
                       "customer_mobile_e164", "expires_on", "generated"},   # v1.1 CR-4 (migration 0015)
    # v1.1 (migration 0015): CR-1 room types, CR-2 user access configuration
    "room_types": {"id", "resort_id", "type_name", "description", "size_sqft", "max_guests", "standard_guest_count",
                   "is_active", "created_at", "updated_at"},
    "user_menu_access": {"user_id", "menu_code", "granted", "updated_by_user_id", "updated_at"},
    # 10 Dec 2026 accounts (migration 0021)
    "expenses": {"id", "resort_id", "expense_date", "category", "amount", "paid_to", "payment_mode", "bill_reference",
                 "note", "created_by_user_id", "created_at", "voided_at", "voided_by_user_id", "void_reason"},
    # 11 Dec 2026 account categories and other income (migration 0023)
    "account_categories": {"id", "resort_id", "kind", "code", "label", "in_profit", "needs_note", "is_active",
                           "sort_order", "created_by_user_id", "created_at"},
    "incomes": {"id", "resort_id", "income_date", "category", "amount", "received_from", "payment_mode", "reference",
                "note", "created_by_user_id", "created_at", "voided_at", "voided_by_user_id", "void_reason"},
    # 12 Dec 2026 UPI payment screenshots (migration 0025)
    "payment_proofs": {"id", "resort_id", "booking_id", "payment_id", "conversation_id", "provider_media_id",
                       "mime_type", "content", "read_reference", "read_amount", "ocr_text", "created_at"},
    # 14 Dec 2026 child charges by age band (migration 0027)
    "child_age_charges": {"id", "resort_id", "age_from", "age_to", "charge_per_night", "label", "is_active",
                          "recorded_at", "superseded_at", "supersedes_id"},
    # 10 Dec 2026 mobile apps (migration 0022)
    "app_keys": {"id", "resort_id", "app_code", "user_id", "key_hash", "key_hint", "created_by_user_id", "created_at",
                 "revoked_at", "revoked_by_user_id", "last_used_at"},
    "retention_runs": {"id", "resort_id", "cutoff_date", "customers_anonymised", "ran_at"},
    "backup_runs": {"id", "kind", "started_at", "finished_at", "succeeded", "details"},
    "security_events": {"id", "event_type", "source", "details", "created_at"},
    # Phase 5 (migration 0010)
    "guest_id_documents": {"id", "booking_guest_id", "content_type", "encrypted_content", "size_bytes",
                           "uploaded_by_user_id", "uploaded_at", "delete_after", "purged_at"},
    "security_deposits": {"id", "booking_id", "amount", "method", "reference", "collected_by_user_id", "collected_at",
                          "status", "deduction", "deduction_reason", "returned_by_user_id", "returned_at",
                          "collected_stage", "refund_method", "refund_reference"},     # 18 Dec 2026 (0029)
    "booking_sources": {"id", "resort_id", "source_name", "channel", "sends_payment_link", "sort_order", "is_active",
                        "created_at", "updated_at"},                                   # 18 Dec 2026 (0029)
}
PHASE2_COLUMNS = {
    "inventory_allocations": {"client_ip", "device_id"},
    "bookings": {"whole_resort", "rounding_adjustment", "price_list_as_of", "customer_mobile_verified",
                 "discount_rule_id", "discount_code", "manual_discount_percent", "manual_discount_reason",
                 "discount_by_user_id",
                 "package_code",    # 8 Dec 2026 CR-8 corporate package (migration 0017)
                 "bill_sent_at",    # 12 Dec 2026 bill sent on WhatsApp (migration 0024)
                 "booking_source_id", "manual_discount_flat"},   # 18 Dec 2026 (migration 0029)
    "booking_price_lines": {"room_id", "tax_detail", "amendment_id", "discount_amount"},
    "enquiries": {"booking_id", "request_type", "adults", "child_ages", "room_ids", "whole_resort",
                  "food_requirements", "availability_result", "quoted_total", "quoted_at", "follow_up_at", "remarks",
                  "package"},   # 14 Dec 2026 corporate enquiries (migration 0028)
    "pricing_rules": {"room_id"},
    "resort_configuration": {"children_count_in_standard", "free_child_max_age", "quote_validity_minutes",
                             "otp_validity_minutes", "otp_max_attempts", "otp_requests_per_mobile_per_hour",
                             "otp_requests_per_ip_per_hour", "holds_per_customer_per_day", "holds_per_ip_per_hour",
                             "offline_balance_methods", "resort_cancel_refund_percent",
                             "service_charges_taxable", "early_checkin_charge", "late_checkout_charge",
                             "security_deposit_amount", "id_copy_retention_days", "late_arrival_alert_hours",
                             "food_late_change_allowed", "staff_hours_start", "staff_hours_end",
                             "chatbot_enabled", "chatbot_unanswered_limit", "personal_data_retention_years",
                             "personal_data_retention_months", "manual_discount_max_percent",
                             "rooms_bookable_separately", "advance_type",   # 4 Dec 2026 CR-6, CR-7
                             "corporate_enabled", "corporate_rate_per_person", "corporate_min_persons",
                             "corporate_max_persons", "corporate_check_in_time", "corporate_check_out_time",
                             "corporate_alcohol_policy",   # 8 Dec 2026 CR-8 (migration 0017)
                             "gst_enabled"},   # 9 Dec 2026 GST switch (migration 0020)
    "data_subject_requests": {"channel", "details", "due_at", "recorded_by_user_id"},
    "booking_food_selections": {"updated_at", "updated_by_user_id"},
    "whatsapp_conversations": {"bot_context", "assigned_user_id", "handover_at", "closed_at", "updated_at"},
    "whatsapp_messages": {"sender", "sent_by_user_id", "notification_id", "status_updated_at"},
    "chatbot_knowledge_articles": {"keywords", "sort_order"},
    "notification_templates": {"description", "updated_by_user_id", "updated_at"},
    "notifications": {"fallback_of_id"},
    "resorts": {"legal_name", "gstin", "billing_address", "state_name", "invoice_prefix",
                "brand_color",   # application colour picked by the administrator
                "property_type", "whole_property_capacity", "upi_ids",   # v1.1 CR-1, CR-3
                "payment_check_mobile"},   # 12 Dec 2026 payment check on WhatsApp (migration 0025)
    "refunds": {"refund_type"},
    "users": {"username", "password_hash"},     # 12 Dec 2026 local staff sign-in (migration 0026)
    "invoices": {"refund_id", "printed_count"},
}


def test_schema_matches_consolidated_spec(runtime_tx):
    """Every table and column in Resort_booking_schema_consolidated.sql exists (except the
    conditional discount_rules table, D-34), plus exactly the documented Phase 2 additions."""
    spec = _spec_tables()
    spec.pop("discount_rules")
    expected = {t: set(c) | PHASE2_COLUMNS.get(t, set()) for t, c in spec.items()}
    expected.update(PHASE2_TABLES)
    rows = runtime_tx.execute(text(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'resort_app'"
    )).all()
    actual: dict[str, set[str]] = {}
    for t, c in rows:
        actual.setdefault(t, set()).add(c)
    assert set(actual) == set(expected), f"table mismatch: {set(actual) ^ set(expected)}"
    for t, cols in expected.items():
        assert actual[t] == cols, f"{t}: {actual[t] ^ cols}"
    assert len(actual) == 67    # + booking_sources (migration 0029)


def test_api_connects_as_non_owner_runtime_role(runtime_tx):
    """B10: the runtime role must not own tables."""
    owner = runtime_tx.execute(text("SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname='resort_app'")).all()
    assert owner == [("resort_migrator",)]
    assert runtime_tx.execute(text("SELECT current_user")).scalar() == "resort_app_runtime"
    su = runtime_tx.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user")).one()
    assert su == (False, False)


def _expect(conn, sql, params=None, exc=IntegrityError, match=None):
    sp = conn.begin_nested()
    with pytest.raises(exc) as ei:
        conn.execute(text(sql), params or {})
    sp.rollback()
    if match:
        assert match in str(ei.value)


def test_db033_runtime_cannot_alter_audit_log(runtime_tx):
    """DB-033: runtime role attempts to delete / update audit log -> permission denied."""
    _expect(runtime_tx, "DELETE FROM audit_logs", exc=ProgrammingError, match="permission denied")
    _expect(runtime_tx, "UPDATE audit_logs SET action='X'", exc=ProgrammingError, match="permission denied")
    _expect(runtime_tx, "DELETE FROM booking_status_history", exc=ProgrammingError, match="permission denied")


def test_db034_overlapping_configuration_periods_rejected(runtime_tx):
    """DB-034: two configuration periods for the same resort cannot overlap."""
    rid = runtime_tx.execute(text("SELECT id FROM resorts LIMIT 1")).scalar()
    _expect(runtime_tx, "INSERT INTO resort_configuration (resort_id, effective_from, max_total_guests) "
                        "VALUES (:r, DATE '2027-06-01', 8)", {"r": rid}, match="excl_config_overlap")


@pytest.mark.parametrize("minutes,ok", [(14, False), (15, True), (1440, True), (1441, False)])
def test_db038_payment_link_validity_range_in_database(runtime_tx, minutes, ok):
    """DB-038: link validity outside 15..1440 minutes is rejected by the database."""
    sql = "UPDATE resort_configuration SET payment_link_validity_minutes = :m"
    if ok:
        runtime_tx.execute(text(sql), {"m": minutes})
    else:
        _expect(runtime_tx, sql, {"m": minutes}, match="payment_link_validity_minutes_check")


def test_db060_runtime_cannot_update_rate_in_place(runtime_tx):
    """DB-060: runtime role may only close a price row (superseded_at), never change amounts."""
    rid = runtime_tx.execute(text("SELECT id FROM resorts LIMIT 1")).scalar()
    pid = runtime_tx.execute(text(
        "INSERT INTO pricing_rules (resort_id, rule_name, rule_type, priority, valid_from, nightly_rate) "
        "VALUES (:r, 'Test weekday', 'WEEKDAY', 10, DATE '2026-12-01', 15000) RETURNING id"), {"r": rid}).scalar()
    _expect(runtime_tx, "UPDATE pricing_rules SET nightly_rate = 1 WHERE id = :i", {"i": pid},
            exc=ProgrammingError, match="permission denied")
    runtime_tx.execute(text("UPDATE pricing_rules SET superseded_at = now() WHERE id = :i"), {"i": pid})


def test_terms_versions_are_immutable_for_runtime(runtime_tx):
    """A5.11: the accepted version must be reproducible, so versions are never edited."""
    _expect(runtime_tx, "UPDATE terms_versions SET content = 'x'", exc=ProgrammingError, match="permission denied")


def _alloc(conn, rid, a, b, status="HELD", rooms=()):
    aid = conn.execute(text(
        "INSERT INTO inventory_allocations (resort_id, stay_dates, status, hold_expires_at) VALUES "
        "(:r, daterange(CAST(:a AS date), CAST(:b AS date), '[)'), CAST(:s AS resort_app.allocation_status), "
        "now() + interval '10 minutes') RETURNING id"), {"r": rid, "a": a, "b": b, "s": status}).scalar()
    for room in rooms:
        conn.execute(text("INSERT INTO allocation_rooms (allocation_id, room_id) VALUES (:a, :r)"),
                     {"a": aid, "r": room})
    return aid


def test_db003_db004_room_overlap_and_adjacent_stays(runtime_tx):
    """DB-003 (schema level, per room): an overlapping active allocation of the same room is
    rejected; another room on the same nights is allowed (rooms are let separately);
    DB-004: adjacent stays are allowed."""
    rid = runtime_tx.execute(text("SELECT id FROM resorts LIMIT 1")).scalar()
    r1, r2 = runtime_tx.execute(text("SELECT id FROM rooms ORDER BY id LIMIT 2")).scalars().all()
    _alloc(runtime_tx, rid, "2027-09-10", "2027-09-12", "CONFIRMED", [r1])
    _alloc(runtime_tx, rid, "2027-09-12", "2027-09-13", "HELD", [r1])          # adjacent: ok
    _alloc(runtime_tx, rid, "2027-09-10", "2027-09-12", "HELD", [r2])          # other room: ok
    sp = runtime_tx.begin_nested()
    with pytest.raises(IntegrityError) as ei:
        _alloc(runtime_tx, rid, "2027-09-11", "2027-09-14", "HELD", [r1])
    sp.rollback()
    assert "excl_room_overlap" in str(ei.value)


def test_allocation_rooms_follow_parent_status(runtime_tx):
    """Room rows copy dates/status from the allocation (trigger); the runtime role cannot
    change them directly, so they can never disagree."""
    rid = runtime_tx.execute(text("SELECT id FROM resorts LIMIT 1")).scalar()
    r1 = runtime_tx.execute(text("SELECT id FROM rooms ORDER BY id LIMIT 1")).scalar()
    aid = _alloc(runtime_tx, rid, "2027-09-20", "2027-09-22", "HELD", [r1])
    row = runtime_tx.execute(text("SELECT status::text, lower(stay_dates) FROM allocation_rooms "
                                  "WHERE allocation_id = :a"), {"a": aid}).one()
    assert row[0] == "HELD" and str(row[1]) == "2027-09-20"
    runtime_tx.execute(text("UPDATE inventory_allocations SET status = 'EXPIRED' WHERE id = :a"), {"a": aid})
    assert runtime_tx.execute(text("SELECT status::text FROM allocation_rooms WHERE allocation_id = :a"),
                              {"a": aid}).scalar() == "EXPIRED"
    _alloc(runtime_tx, rid, "2027-09-20", "2027-09-22", "HELD", [r1])  # room free again
    _expect(runtime_tx, "UPDATE allocation_rooms SET status = 'HELD'", exc=ProgrammingError,
            match="permission denied")


def test_price_lines_and_tax_rates_cannot_be_edited(runtime_tx):
    """B6.6 snapshot and A10: booking price lines and tax rates are never edited in place."""
    _expect(runtime_tx, "UPDATE booking_price_lines SET line_total = 1", exc=ProgrammingError,
            match="permission denied")
    _expect(runtime_tx, "UPDATE tax_rules SET tax_rate = 1", exc=ProgrammingError, match="permission denied")
    runtime_tx.execute(text("UPDATE tax_rules SET valid_to = DATE '2030-01-01' WHERE false"))


def test_db009_tenth_cancellation_tier_rejected(runtime_tx):
    """DB-009: a policy may contain at most nine tiers."""
    rid = runtime_tx.execute(text("SELECT id FROM resorts LIMIT 1")).scalar()
    pid = runtime_tx.execute(text("INSERT INTO cancellation_policies (resort_id, policy_name, effective_from) "
                                  "VALUES (:r, 'Test', DATE '2026-12-01') RETURNING id"), {"r": rid}).scalar()
    for n in range(1, 10):
        runtime_tx.execute(text(
            "INSERT INTO cancellation_policy_tiers (policy_id, tier_number, min_hours_before_checkin, "
            "max_hours_before_checkin, refund_percentage, applies_to) VALUES (:p, :n, :lo, :hi, 50, 'BOTH')"),
            {"p": pid, "n": n, "lo": n * 24, "hi": n * 24 + 24})
    _expect(runtime_tx, "INSERT INTO cancellation_policy_tiers (policy_id, tier_number, min_hours_before_checkin, "
                        "refund_percentage, applies_to) VALUES (:p, 10, 0, 0, 'BOTH')", {"p": pid},
            match="tier_number_check")


def test_db010_tenth_menu_option_rejected(runtime_tx):
    """DB-010: a meal may contain at most nine options."""
    mid = runtime_tx.execute(text("SELECT id FROM food_meals WHERE meal_type = 'BREAKFAST'")).scalar()
    used = set(runtime_tx.execute(text("SELECT option_number FROM food_menu_options WHERE meal_id = :m"),
                                  {"m": mid}).scalars())
    for n in (n for n in range(1, 10) if n not in used):          # fill up to nine options
        runtime_tx.execute(text("INSERT INTO food_menu_options (meal_id, option_number, option_name) "
                                "VALUES (:m, :n, :o)"), {"m": mid, "n": n, "o": f"Option {n}"})
    _expect(runtime_tx, "INSERT INTO food_menu_options (meal_id, option_number, option_name) "
                        "VALUES (:m, 10, 'Option 10')", {"m": mid}, match="option_number_check")


def test_payment_link_row_expiry_window(runtime_tx):
    """B6.12.5a: each link row must expire between 15 minutes and 1 day after creation."""
    rid = runtime_tx.execute(text("SELECT id FROM resorts LIMIT 1")).scalar()
    uid = runtime_tx.execute(text(  # own test user, so the test does not depend on others having signed in
        "INSERT INTO users (resort_id, identity_provider_subject, display_name) SELECT id, 'test-subject-' || "
        "gen_random_uuid(), 'Schema Test User' FROM resorts LIMIT 1 RETURNING id")).scalar()
    cust = runtime_tx.execute(text("INSERT INTO customers (resort_id, full_name, mobile_e164) "
                                   "VALUES (:r, 'Test Customer', '+919800000001') RETURNING id"), {"r": rid}).scalar()
    alloc = runtime_tx.execute(text(
        "INSERT INTO inventory_allocations (resort_id, stay_dates, status, hold_expires_at) VALUES "
        "(:r, daterange(DATE '2027-02-01', DATE '2027-02-02'), 'HELD', now() + interval '1 hour') RETURNING id"),
        {"r": rid}).scalar()
    bid = runtime_tx.execute(text(
        "INSERT INTO bookings (resort_id, customer_id, inventory_allocation_id, booking_reference, check_in, "
        "check_out, guest_count, adult_count, child_count, booking_channel) VALUES "
        "(:r, :c, :a, 'TST-0001', DATE '2027-02-01', DATE '2027-02-02', 2, 2, 0, 'VOICE') RETURNING id"),
        {"r": rid, "c": cust, "a": alloc}).scalar()
    ins = ("INSERT INTO payment_links (booking_id, purpose, provider, amount, sent_via_whatsapp, "
           "created_by_user_id, expires_at) VALUES (:b, 'BOOKING', 'razorpay', 1000, true, :u, now() + CAST(:i AS interval))")
    runtime_tx.execute(text(ins), {"b": bid, "u": uid, "i": "60 minutes"})
    _expect(runtime_tx, ins, {"b": bid, "u": uid, "i": "14 minutes"}, match="payment_links_check")
    _expect(runtime_tx, ins, {"b": bid, "u": uid, "i": "1 day 1 minute"}, match="payment_links_check")
