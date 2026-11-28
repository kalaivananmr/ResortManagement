-- Extracted verbatim from Resort_Booking_Development_Specification_v2.0.md, sections: B6.12.1-B6.12.12 (B6.12.11 discount_rules excluded: conditional on open decision D-34)
SET search_path TO resort_app, public;

-- Late-success and reconciliation path (8.3, DB-007) had no status.

-- Distinguish customer stays from resort date blocks (A5.7).
CREATE TYPE allocation_kind AS ENUM ('BOOKING', 'DATE_BLOCK');

CREATE TYPE booking_payment_state AS ENUM (
  'NOT_PAID', 'ADVANCE_PAID', 'FULLY_PAID', 'ADDITIONAL_DUE', 'OVERDUE',
  'REFUND_DUE', 'PARTIALLY_REFUNDED', 'REFUNDED', 'NEEDS_REVIEW'
);

CREATE TYPE payment_method AS ENUM (
  'UPI', 'CARD', 'NET_BANKING', 'WALLET', 'BANK_TRANSFER', 'CASH', 'OTHER'
);

ALTER TABLE resort_configuration
  ADD COLUMN min_total_guests INTEGER CHECK (min_total_guests IS NULL OR min_total_guests > 0),
  ADD COLUMN standard_guest_count INTEGER,          -- open item 1; NULL until decided
  ADD COLUMN min_nights SMALLINT CHECK (min_nights IS NULL OR min_nights >= 1),        -- admin-set (A5.8)
  ADD COLUMN max_nights SMALLINT CHECK (max_nights IS NULL OR max_nights >= 1),        -- admin-set (A5.8)
  ADD COLUMN max_advance_booking_days INTEGER,      -- admin-set (A5.8)
  ADD COLUMN same_day_booking_cutoff TIME,          -- admin-set (A5.8)
  ADD COLUMN max_active_holds_per_customer SMALLINT NOT NULL DEFAULT 1
    CHECK (max_active_holds_per_customer >= 1),     -- A5.10, proposed default
  ADD COLUMN payment_link_validity_minutes INTEGER
    CHECK (payment_link_validity_minutes BETWEEN 15 AND 1440),  -- decided; NULL = links disabled until set
  ADD COLUMN date_change_cutoff_hours INTEGER
    CHECK (date_change_cutoff_hours IS NULL OR date_change_cutoff_hours >= 0),  -- optional; NULL = no cut-off
  ADD COLUMN max_date_changes SMALLINT
    CHECK (max_date_changes IS NULL OR max_date_changes >= 0),    -- admin-set; NULL = changes disabled until set
  ADD COLUMN date_change_fee_type VARCHAR(10) NOT NULL DEFAULT 'NONE'
    CHECK (date_change_fee_type IN ('NONE', 'FIXED', 'PERCENT')),  -- admin-set (decided)
  ADD COLUMN date_change_fee_value NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (date_change_fee_value >= 0),
  ADD COLUMN refund_lower_date_change_cost BOOLEAN NOT NULL DEFAULT FALSE,  -- decided: default no refund
  ADD COLUMN date_change_horizon_value SMALLINT
    CHECK (date_change_horizon_value IS NULL OR date_change_horizon_value > 0),  -- decided: admin-set
  ADD COLUMN date_change_horizon_unit VARCHAR(6)
    CHECK (date_change_horizon_unit IN ('WEEKS', 'MONTHS')),
  ADD COLUMN date_change_rate_basis VARCHAR(20) NOT NULL DEFAULT 'ORIGINAL_RATE_CARD'
    CHECK (date_change_rate_basis IN ('ORIGINAL_AVERAGE', 'ORIGINAL_RATE_CARD')),  -- decided D-17k: original price list
  ADD CONSTRAINT chk_horizon CHECK ((date_change_horizon_value IS NULL) = (date_change_horizon_unit IS NULL)),
  ADD CONSTRAINT chk_change_fee CHECK (
    (date_change_fee_type = 'NONE' AND date_change_fee_value = 0)
    OR (date_change_fee_type = 'FIXED')
    OR (date_change_fee_type = 'PERCENT' AND date_change_fee_value <= 100)),
  ADD COLUMN balance_deadline_type VARCHAR(20)
    CHECK (balance_deadline_type IN ('IMMEDIATE', 'HOURS_BEFORE_CHECKIN', 'DAYS_BEFORE_CHECKIN', 'CUSTOM')),
  ADD COLUMN balance_deadline_value INTEGER,
  ADD COLUMN rounding_rule VARCHAR(30),             -- D-28
  ADD COLUMN child_max_age SMALLINT NOT NULL DEFAULT 12
    CHECK (child_max_age BETWEEN 0 AND 17),         -- decided: child <= 12, adult > 12
  -- house-rules placeholder values (A5.12)
  ADD COLUMN visitor_hours_start TIME,
  ADD COLUMN visitor_hours_end TIME,
  ADD COLUMN quiet_hours_start TIME,
  ADD COLUMN quiet_hours_end TIME,
  ADD COLUMN pool_hours_start TIME,
  ADD COLUMN pool_hours_end TIME,
  ADD COLUMN pool_child_supervision_age SMALLINT,
  ADD COLUMN smoking_cleaning_fee NUMERIC(12,2) CHECK (smoking_cleaning_fee >= 0),
  ADD COLUMN outside_alcohol_policy VARCHAR(20)
    CHECK (outside_alcohol_policy IN ('PRIVATE_ROOMS_ONLY', 'NOT_PERMITTED')),
  ADD COLUMN pet_policy VARCHAR(20)
    CHECK (pet_policy IN ('NOT_PERMITTED', 'PET_FRIENDLY_ROOMS')),
  ADD CONSTRAINT chk_nights CHECK (min_nights IS NULL OR max_nights IS NULL OR max_nights >= min_nights);

ALTER TABLE resort_configuration
  ADD CONSTRAINT excl_config_overlap EXCLUDE USING GIST (
    resort_id WITH =,
    daterange(effective_from, COALESCE(effective_to + 1, 'infinity'::date), '[)') WITH &&
  );

ALTER TABLE customers
  ADD COLUMN mobile_verified_at TIMESTAMPTZ,
  ADD COLUMN merged_into_customer_id BIGINT REFERENCES customers(id),
  ADD COLUMN anonymised_at TIMESTAMPTZ;

CREATE TABLE customer_consents (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  customer_id BIGINT NOT NULL REFERENCES customers(id),
  consent_type VARCHAR(30) NOT NULL
    CHECK (consent_type IN ('PRIVACY_NOTICE', 'WHATSAPP_OPT_IN', 'MARKETING')),
  granted BOOLEAN NOT NULL,
  channel enquiry_channel NOT NULL,
  notice_version VARCHAR(30),
  recorded_by_user_id BIGINT REFERENCES users(id),
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_consents_customer ON customer_consents (customer_id, consent_type, recorded_at DESC);

CREATE TABLE data_subject_requests (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  customer_id BIGINT NOT NULL REFERENCES customers(id),
  request_type VARCHAR(20) NOT NULL CHECK (request_type IN ('ACCESS', 'CORRECTION', 'DELETION', 'WITHDRAW_CONSENT')),
  status VARCHAR(20) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'COMPLETED', 'REJECTED')),
  resolution_notes TEXT,
  handled_by_user_id BIGINT REFERENCES users(id),
  received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  closed_at TIMESTAMPTZ
);

CREATE TABLE permissions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  permission_code VARCHAR(80) NOT NULL UNIQUE,   -- e.g. 'booking.cancel_on_behalf', 'refund.approve'
  description VARCHAR(200) NOT NULL
);

CREATE TABLE role_permissions (
  role_id BIGINT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  permission_id BIGINT NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
  PRIMARY KEY (role_id, permission_id)
);

ALTER TABLE inventory_allocations
  ADD COLUMN allocation_kind allocation_kind NOT NULL DEFAULT 'BOOKING',
  ADD COLUMN block_reason TEXT,
  ADD COLUMN created_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN customer_id BIGINT REFERENCES customers(id),   -- for active-hold limit
  ADD CONSTRAINT chk_block_reason CHECK (allocation_kind <> 'DATE_BLOCK' OR block_reason IS NOT NULL);

CREATE INDEX idx_allocations_customer_held
  ON inventory_allocations (customer_id) WHERE status = 'HELD';

CREATE TABLE terms_versions (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  document_type VARCHAR(30) NOT NULL CHECK (document_type IN ('TERMS', 'HOUSE_RULES', 'PRIVACY_NOTICE')),
  version_label VARCHAR(30) NOT NULL,
  content TEXT NOT NULL,
  effective_from TIMESTAMPTZ NOT NULL,
  created_by_user_id BIGINT REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (resort_id, document_type, version_label)
);

ALTER TABLE bookings
  ADD COLUMN cancellation_policy_id BIGINT REFERENCES cancellation_policies(id),
  ADD COLUMN idempotency_key VARCHAR(120) UNIQUE,
  ADD COLUMN created_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN subtotal_amount NUMERIC(12,2),
  ADD COLUMN discount_amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
  ADD COLUMN tax_amount NUMERIC(12,2),
  ADD COLUMN total_amount NUMERIC(12,2),
  ADD COLUMN non_refundable_amount NUMERIC(12,2),
  ADD COLUMN cancelled_by VARCHAR(20) CHECK (cancelled_by IN ('CUSTOMER', 'STAFF_FOR_CUSTOMER', 'RESORT')),
  ADD COLUMN cancellation_reason TEXT,
  ADD COLUMN checked_in_at TIMESTAMPTZ,
  ADD COLUMN checked_out_at TIMESTAMPTZ,
  ADD COLUMN payment_state booking_payment_state NOT NULL DEFAULT 'NOT_PAID',
  ADD COLUMN amount_paid NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (amount_paid >= 0),
  ADD COLUMN amount_refunded NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (amount_refunded >= 0),
  ADD COLUMN amount_due NUMERIC(12,2) NOT NULL DEFAULT 0,
  ADD COLUMN next_due_at TIMESTAMPTZ,
  ADD COLUMN payment_state_updated_at TIMESTAMPTZ,
  ADD COLUMN date_change_count SMALLINT NOT NULL DEFAULT 0 CHECK (date_change_count >= 0),
  ADD CONSTRAINT chk_confirmed_totals CHECK (
    status = 'PENDING_PAYMENT' OR status = 'EXPIRED'
    OR (total_amount IS NOT NULL AND cancellation_policy_id IS NOT NULL)
  );

CREATE TABLE booking_terms_acceptance (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  terms_version_id BIGINT NOT NULL REFERENCES terms_versions(id),
  accepted_via enquiry_channel NOT NULL,
  accepted_by VARCHAR(20) NOT NULL CHECK (accepted_by IN ('CUSTOMER', 'STAFF_VERBAL')),
  staff_user_id BIGINT REFERENCES users(id),
  rendered_content TEXT NOT NULL,     -- exact text shown, placeholders filled
  accepted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (booking_id, terms_version_id)
);

ALTER TABLE booking_guests
  ADD COLUMN id_document_type VARCHAR(30),      -- adults: government photo ID (A5.9)
  ADD COLUMN id_document_number VARCHAR(60),    -- encrypt at rest; copy storage per D-20
  ADD COLUMN id_verified_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN id_verified_at TIMESTAMPTZ;

-- (continues)

CREATE TABLE booking_amendments (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id),
  amendment_type VARCHAR(30) NOT NULL
    CHECK (amendment_type IN ('DATES', 'GUESTS', 'FOOD', 'CONTACT')),
  old_values JSONB NOT NULL,
  new_values JSONB NOT NULL,
  old_allocation_id BIGINT REFERENCES inventory_allocations(id),
  new_allocation_id BIGINT REFERENCES inventory_allocations(id),
  price_difference NUMERIC(12,2) NOT NULL DEFAULT 0,
  fee_amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (fee_amount >= 0),   -- from config at change time
  lower_cost_refunded BOOLEAN,                                          -- config value at change time
  old_cancellation_policy_id BIGINT REFERENCES cancellation_policies(id),
  new_cancellation_policy_id BIGINT REFERENCES cancellation_policies(id),
  rate_basis VARCHAR(20),                                               -- config value at change time
  requested_via enquiry_channel NOT NULL,
  performed_by_user_id BIGINT REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE booking_payment_state_history (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  old_state booking_payment_state,
  new_state booking_payment_state NOT NULL,
  amount_paid NUMERIC(12,2) NOT NULL,
  amount_due NUMERIC(12,2) NOT NULL,
  source VARCHAR(20) NOT NULL
    CHECK (source IN ('PAYMENT', 'REFUND', 'AMENDMENT', 'CANCELLATION', 'RECONCILIATION', 'SCHEDULER', 'STAFF')),
  source_ref VARCHAR(120),
  changed_by_user_id BIGINT REFERENCES users(id),
  changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_pay_state_hist_booking ON booking_payment_state_history (booking_id, changed_at);

CREATE TABLE payment_links (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id),
  payment_id BIGINT REFERENCES payments(id),
  purpose VARCHAR(12) NOT NULL CHECK (purpose IN ('BOOKING', 'BALANCE', 'ADDITIONAL')),
  provider VARCHAR(40) NOT NULL,
  provider_link_id VARCHAR(120) UNIQUE,
  short_url VARCHAR(300),
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  status VARCHAR(12) NOT NULL DEFAULT 'CREATED'
    CHECK (status IN ('CREATED', 'PAID', 'EXPIRED', 'CANCELLED')),
  sent_via_whatsapp BOOLEAN NOT NULL DEFAULT FALSE,
  sent_via_email BOOLEAN NOT NULL DEFAULT FALSE,
  created_by_user_id BIGINT NOT NULL REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  expires_at TIMESTAMPTZ NOT NULL,
  CHECK (expires_at >= created_at + INTERVAL '15 minutes'
     AND expires_at <= created_at + INTERVAL '1 day'),
  CHECK (sent_via_whatsapp OR sent_via_email)
);
CREATE INDEX idx_payment_links_open ON payment_links (expires_at) WHERE status = 'CREATED';

CREATE TABLE special_dates (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  date_type VARCHAR(30) NOT NULL
    CHECK (date_type IN ('FESTIVAL', 'LONG_WEEKEND', 'SEASON', 'PEAK', 'OVERRIDE')),
  label VARCHAR(120) NOT NULL,
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (end_date >= start_date)
);

ALTER TABLE pricing_rules
  ADD COLUMN special_date_id BIGINT REFERENCES special_dates(id),
  ADD COLUMN min_nights SMALLINT,                          -- admin-set (A5.8)
  ADD CONSTRAINT chk_rule_type CHECK (rule_type IN
    ('BASE', 'WEEKDAY', 'WEEKEND', 'SPECIAL_DATE', 'SEASON', 'DATE_OVERRIDE'));

ALTER TABLE tax_rules
  ADD COLUMN taxable_value_min NUMERIC(12,2),   -- tariff band lower bound, if tax depends on tariff
  ADD COLUMN taxable_value_max NUMERIC(12,2),
  ADD COLUMN sac_code VARCHAR(10),
  ADD CONSTRAINT chk_tax_applies CHECK (applies_to IN ('ACCOMMODATION', 'FOOD', 'GUEST_CHARGE', 'SERVICE', 'ALL'));

ALTER TABLE pricing_rules
  ADD COLUMN recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD COLUMN superseded_at TIMESTAMPTZ,
  ADD COLUMN supersedes_id BIGINT REFERENCES pricing_rules(id),
  ADD CONSTRAINT chk_pr_hist CHECK (superseded_at IS NULL OR superseded_at >= recorded_at);
ALTER TABLE special_dates
  ADD COLUMN recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD COLUMN superseded_at TIMESTAMPTZ,
  ADD COLUMN supersedes_id BIGINT REFERENCES special_dates(id);
ALTER TABLE guest_charge_rules
  ADD COLUMN recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD COLUMN superseded_at TIMESTAMPTZ,
  ADD COLUMN supersedes_id BIGINT REFERENCES guest_charge_rules(id);
ALTER TABLE food_pricing_rules
  ADD COLUMN recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD COLUMN superseded_at TIMESTAMPTZ,
  ADD COLUMN supersedes_id BIGINT REFERENCES food_pricing_rules(id);

CREATE INDEX idx_pricing_rules_asof
  ON pricing_rules (resort_id, recorded_at, superseded_at);

-- Runtime role may only close a row, never change its amounts.
REVOKE UPDATE ON pricing_rules, special_dates, guest_charge_rules, food_pricing_rules
  FROM resort_app_runtime;
GRANT UPDATE (superseded_at) ON pricing_rules, special_dates, guest_charge_rules, food_pricing_rules
  TO resort_app_runtime;

ALTER TABLE food_meals
  ADD COLUMN available_on_arrival_day BOOLEAN,     -- D-31; NULL until decided
  ADD COLUMN available_on_departure_day BOOLEAN;   -- D-31

CREATE TABLE food_selection_overrides (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_food_selection_id BIGINT NOT NULL REFERENCES booking_food_selections(id),
  requested_by_user_id BIGINT REFERENCES users(id),
  approved_by_user_id BIGINT NOT NULL REFERENCES users(id),
  reason TEXT NOT NULL,
  approved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (requested_by_user_id IS NULL OR approved_by_user_id <> requested_by_user_id)
);

ALTER TABLE payments
  ADD COLUMN method payment_method,                    -- A6.4 requires payment method
  ADD COLUMN is_offline BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN offline_reference VARCHAR(120),
  ADD COLUMN recorded_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN verified_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN failure_reason VARCHAR(200),
  ADD COLUMN provider_order_expires_at TIMESTAMPTZ,
  ADD COLUMN gateway_payload JSONB,                    -- redacted; no card data
  ADD CONSTRAINT chk_offline_verify CHECK (
    NOT is_offline OR verified_by_user_id IS NULL OR verified_by_user_id <> recorded_by_user_id
  );

ALTER TABLE refunds
  DROP CONSTRAINT IF EXISTS refunds_status_check,
  ADD CONSTRAINT refunds_status_check CHECK (status IN ('PENDING', 'PROCESSING', 'SUCCESS', 'FAILED')),
  ADD COLUMN method payment_method,
  ADD COLUMN initiated_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN approved_by_user_id BIGINT REFERENCES users(id);

-- Allow FULL and ADDITIONAL components (full-payment bookings and post-confirmation charges).
ALTER TABLE booking_payment_schedule
  DROP CONSTRAINT IF EXISTS booking_payment_schedule_payment_component_check,
  ADD CONSTRAINT booking_payment_schedule_payment_component_check
    CHECK (payment_component IN ('ADVANCE', 'BALANCE', 'FULL', 'ADDITIONAL'));
ALTER TABLE booking_payment_schedule
  DROP CONSTRAINT IF EXISTS booking_payment_schedule_booking_id_payment_component_key;
-- ADDITIONAL may occur more than once; keep uniqueness for the others:
CREATE UNIQUE INDEX uq_schedule_component
  ON booking_payment_schedule (booking_id, payment_component)
  WHERE payment_component IN ('ADVANCE', 'BALANCE', 'FULL');

CREATE TABLE invoice_sequences (
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  financial_year VARCHAR(9) NOT NULL,          -- e.g. '2026-27'
  document_type VARCHAR(12) NOT NULL CHECK (document_type IN ('INVOICE', 'CREDIT_NOTE')),
  next_number BIGINT NOT NULL DEFAULT 1,
  PRIMARY KEY (resort_id, financial_year, document_type)
);

CREATE TABLE invoices (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id),
  document_type VARCHAR(12) NOT NULL CHECK (document_type IN ('INVOICE', 'CREDIT_NOTE')),
  document_number VARCHAR(40) NOT NULL UNIQUE,
  original_invoice_id BIGINT REFERENCES invoices(id),
  taxable_amount NUMERIC(12,2) NOT NULL,
  tax_amount NUMERIC(12,2) NOT NULL,
  total_amount NUMERIC(12,2) NOT NULL,
  tax_breakdown JSONB NOT NULL,
  issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (document_type = 'INVOICE' OR original_invoice_id IS NOT NULL)
);

CREATE TABLE payment_reconciliation_items (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  settlement_date DATE NOT NULL,
  payment_id BIGINT REFERENCES payments(id),
  refund_id BIGINT REFERENCES refunds(id),
  provider_reference VARCHAR(120),
  mismatch_type VARCHAR(30) NOT NULL CHECK (mismatch_type IN
    ('MISSING_IN_SYSTEM', 'MISSING_AT_PROVIDER', 'AMOUNT_MISMATCH', 'STATUS_MISMATCH', 'LATE_SUCCESS')),
  status VARCHAR(20) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'RESOLVED', 'WRITTEN_OFF')),
  resolved_by_user_id BIGINT REFERENCES users(id),
  resolution_notes TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE payment_disputes (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  payment_id BIGINT NOT NULL REFERENCES payments(id),
  provider_dispute_id VARCHAR(120) UNIQUE,
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  status VARCHAR(20) NOT NULL CHECK (status IN ('OPEN', 'WON', 'LOST', 'ACCEPTED')),
  opened_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  closed_at TIMESTAMPTZ
);

CREATE TABLE voice_enquiries (
  enquiry_id BIGINT PRIMARY KEY REFERENCES enquiries(id) ON DELETE CASCADE,
  caller_mobile_e164 VARCHAR(20) NOT NULL,
  call_started_at TIMESTAMPTZ NOT NULL,
  adult_count INTEGER CHECK (adult_count IS NULL OR adult_count >= 0),
  child_count INTEGER CHECK (child_count IS NULL OR child_count >= 0),
  food_requirements TEXT,
  availability_result VARCHAR(20),
  quoted_amount NUMERIC(12,2),
  quote_valid_until TIMESTAMPTZ,
  follow_up_at TIMESTAMPTZ,
  remarks TEXT,
  handled_by_user_id BIGINT NOT NULL REFERENCES users(id)
);

CREATE TABLE whatsapp_conversations (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  customer_id BIGINT REFERENCES customers(id),
  wa_contact_e164 VARCHAR(20) NOT NULL,
  enquiry_id BIGINT REFERENCES enquiries(id),
  state VARCHAR(20) NOT NULL DEFAULT 'BOT'
    CHECK (state IN ('BOT', 'HANDOVER_PENDING', 'WITH_STAFF', 'CLOSED')),
  handover_reason VARCHAR(40),
  last_inbound_at TIMESTAMPTZ,      -- drives the 24-hour customer-service window
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE whatsapp_messages
  ADD COLUMN conversation_id BIGINT REFERENCES whatsapp_conversations(id),
  ADD COLUMN template_name VARCHAR(120),
  ALTER COLUMN enquiry_id DROP NOT NULL;

CREATE TABLE chatbot_knowledge_articles (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  topic VARCHAR(120) NOT NULL,
  language_code VARCHAR(10) NOT NULL DEFAULT 'en',
  approved_answer TEXT NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  approved_by_user_id BIGINT REFERENCES users(id),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE notification_templates (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  event_code VARCHAR(60) NOT NULL,
  channel VARCHAR(12) NOT NULL CHECK (channel IN ('WHATSAPP', 'SMS', 'EMAIL', 'STAFF_APP')),
  language_code VARCHAR(10) NOT NULL DEFAULT 'en',
  provider_template_name VARCHAR(120),     -- approved WhatsApp template
  body TEXT NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (resort_id, event_code, channel, language_code)
);

CREATE TABLE notifications (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  booking_id BIGINT REFERENCES bookings(id),
  customer_id BIGINT REFERENCES customers(id),
  event_code VARCHAR(60) NOT NULL,
  channel VARCHAR(12) NOT NULL,
  dedupe_key VARCHAR(160) NOT NULL UNIQUE,
  payload JSONB NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
    CHECK (status IN ('PENDING', 'SENT', 'DELIVERED', 'READ', 'FAILED', 'SKIPPED_NO_CONSENT')),
  attempts SMALLINT NOT NULL DEFAULT 0,
  next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  provider_message_id VARCHAR(160),
  last_error VARCHAR(300),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  sent_at TIMESTAMPTZ
);
CREATE INDEX idx_notifications_due ON notifications (next_attempt_at) WHERE status = 'PENDING';

REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM resort_app_runtime;
REVOKE UPDATE, DELETE, TRUNCATE ON booking_status_history FROM resort_app_runtime;
