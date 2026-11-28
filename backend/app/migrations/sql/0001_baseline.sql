-- Extracted verbatim from Resort_Booking_Development_Specification_v2.0.md, sections: B6.2-B6.11
SET search_path TO resort_app, public;

CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS resort_app;
SET search_path TO resort_app, public;

CREATE TYPE booking_status AS ENUM (
  'PENDING_PAYMENT', 'CONFIRMED', 'CHECKED_IN',
  'CHECKED_OUT', 'CANCELLED', 'NO_SHOW', 'EXPIRED'
);

CREATE TYPE allocation_status AS ENUM ('HELD', 'CONFIRMED', 'RELEASED', 'EXPIRED');

CREATE TYPE payment_status AS ENUM (
  'INITIATED', 'PENDING', 'SUCCESS', 'FAILED', 'PARTIALLY_REFUNDED', 'REFUNDED'
);

CREATE TYPE payment_kind AS ENUM ('ADVANCE', 'BALANCE', 'FULL', 'ADDITIONAL');

CREATE TYPE enquiry_channel AS ENUM ('VOICE', 'WHATSAPP', 'WEB', 'MOBILE', 'WALK_IN');

CREATE TYPE meal_type AS ENUM ('BREAKFAST', 'LUNCH', 'DINNER');

CREATE TABLE resorts (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name VARCHAR(160) NOT NULL,
  code VARCHAR(40) NOT NULL UNIQUE,
  timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata',
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE resort_configuration (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  effective_from DATE NOT NULL,
  effective_to DATE,
  check_in_time TIME NOT NULL DEFAULT TIME '12:00',
  check_out_time TIME NOT NULL DEFAULT TIME '11:00',
  max_total_guests INTEGER NOT NULL CHECK (max_total_guests > 0),
  max_adults INTEGER CHECK (max_adults IS NULL OR max_adults >= 0),
  max_children INTEGER CHECK (max_children IS NULL OR max_children >= 0),
  advance_amount NUMERIC(12,2) NOT NULL DEFAULT 1000 CHECK (advance_amount >= 0),
  hold_duration_minutes INTEGER NOT NULL DEFAULT 10 CHECK (hold_duration_minutes > 0),
  food_selection_cutoff_hours INTEGER NOT NULL DEFAULT 24 CHECK (food_selection_cutoff_hours >= 0),
  balance_due_before_checkin_hours INTEGER,
  currency CHAR(3) NOT NULL DEFAULT 'INR',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (effective_to IS NULL OR effective_to >= effective_from),
  UNIQUE (resort_id, effective_from)
);

CREATE TABLE customers (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  full_name VARCHAR(160) NOT NULL,
  mobile_e164 VARCHAR(20) NOT NULL,
  email VARCHAR(254),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (resort_id, mobile_e164)
);

CREATE TABLE users (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  identity_provider_subject VARCHAR(200) NOT NULL,
  display_name VARCHAR(160) NOT NULL,
  email VARCHAR(254),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (resort_id, identity_provider_subject)
);

CREATE TABLE roles (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  role_code VARCHAR(50) NOT NULL,
  role_name VARCHAR(100) NOT NULL,
  UNIQUE (resort_id, role_code)
);

CREATE TABLE user_roles (
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role_id BIGINT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, role_id)
);

CREATE TABLE enquiries (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  customer_id BIGINT REFERENCES customers(id),
  channel enquiry_channel NOT NULL,
  requested_check_in DATE,
  requested_check_out DATE,
  guest_count INTEGER CHECK (guest_count IS NULL OR guest_count > 0),
  enquiry_status VARCHAR(30) NOT NULL DEFAULT 'OPEN',
  enquiry_notes TEXT,
  assigned_user_id BIGINT REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (
    requested_check_out IS NULL OR requested_check_in IS NULL
    OR requested_check_out > requested_check_in
  )
);

CREATE TABLE inventory_allocations (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  stay_dates DATERANGE NOT NULL,
  status allocation_status NOT NULL,
  hold_expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (NOT isempty(stay_dates)),
  CHECK (lower_inc(stay_dates) AND NOT upper_inc(stay_dates)),
  CHECK (
    (status = 'HELD' AND hold_expires_at IS NOT NULL)
    OR status <> 'HELD'
  ),
  EXCLUDE USING GIST (
    resort_id WITH =,
    stay_dates WITH &&
  ) WHERE (status IN ('HELD', 'CONFIRMED'))
);

CREATE TABLE bookings (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  customer_id BIGINT NOT NULL REFERENCES customers(id),
  enquiry_id BIGINT REFERENCES enquiries(id),
  inventory_allocation_id BIGINT NOT NULL UNIQUE REFERENCES inventory_allocations(id),
  booking_reference VARCHAR(30) NOT NULL UNIQUE,
  check_in DATE NOT NULL,
  check_out DATE NOT NULL,
  guest_count INTEGER NOT NULL CHECK (guest_count > 0),
  adult_count INTEGER NOT NULL CHECK (adult_count >= 0),
  child_count INTEGER NOT NULL CHECK (child_count >= 0),
  status booking_status NOT NULL DEFAULT 'PENDING_PAYMENT',
  booking_channel enquiry_channel NOT NULL,
  cancellation_policy_snapshot JSONB,
  currency CHAR(3) NOT NULL DEFAULT 'INR',
  confirmed_at TIMESTAMPTZ,
  cancelled_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (check_out > check_in),
  CHECK (guest_count = adult_count + child_count)
);

CREATE TABLE booking_guests (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  guest_name VARCHAR(160),
  guest_type VARCHAR(20) NOT NULL CHECK (guest_type IN ('ADULT', 'CHILD')),
  age_years INTEGER CHECK (age_years IS NULL OR age_years >= 0)
);

CREATE TABLE booking_status_history (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  old_status booking_status,
  new_status booking_status NOT NULL,
  changed_by_user_id BIGINT REFERENCES users(id),
  change_reason TEXT,
  changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE pricing_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  rule_name VARCHAR(120) NOT NULL,
  rule_type VARCHAR(30) NOT NULL,
  priority INTEGER NOT NULL,
  valid_from DATE NOT NULL,
  valid_to DATE,
  day_of_week SMALLINT CHECK (day_of_week BETWEEN 0 AND 6),
  nightly_rate NUMERIC(12,2) NOT NULL CHECK (nightly_rate >= 0),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE booking_price_lines (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  service_date DATE NOT NULL,
  line_type VARCHAR(30) NOT NULL,
  description VARCHAR(200) NOT NULL,
  quantity NUMERIC(10,2) NOT NULL DEFAULT 1 CHECK (quantity >= 0),
  unit_amount NUMERIC(12,2) NOT NULL CHECK (unit_amount >= 0),
  tax_amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (tax_amount >= 0),
  line_total NUMERIC(12,2) NOT NULL CHECK (line_total >= 0),
  source_rule_id BIGINT REFERENCES pricing_rules(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE cancellation_policies (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  policy_name VARCHAR(120) NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  effective_from DATE NOT NULL,
  effective_to DATE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

CREATE TABLE cancellation_policy_tiers (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  policy_id BIGINT NOT NULL REFERENCES cancellation_policies(id) ON DELETE CASCADE,
  tier_number SMALLINT NOT NULL CHECK (tier_number BETWEEN 1 AND 9),
  min_hours_before_checkin NUMERIC(8,2) NOT NULL CHECK (min_hours_before_checkin >= 0),
  max_hours_before_checkin NUMERIC(8,2),
  refund_percentage NUMERIC(5,2) NOT NULL CHECK (refund_percentage BETWEEN 0 AND 100),
  applies_to VARCHAR(20) NOT NULL CHECK (applies_to IN ('ADVANCE', 'FULL_PAYMENT', 'BOTH')),
  UNIQUE (policy_id, tier_number),
  CHECK (
    max_hours_before_checkin IS NULL
    OR max_hours_before_checkin > min_hours_before_checkin
  )
);

CREATE TABLE food_meals (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  meal_type meal_type NOT NULL,
  display_name VARCHAR(80) NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (resort_id, meal_type)
);

CREATE TABLE food_menu_options (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  meal_id BIGINT NOT NULL REFERENCES food_meals(id) ON DELETE CASCADE,
  option_number SMALLINT NOT NULL CHECK (option_number BETWEEN 1 AND 9),
  option_name VARCHAR(120) NOT NULL,
  description TEXT,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (meal_id, option_number),
  UNIQUE (meal_id, option_name)
);

CREATE TABLE food_pricing_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  menu_option_id BIGINT NOT NULL REFERENCES food_menu_options(id),
  pricing_type VARCHAR(20) NOT NULL CHECK (pricing_type IN ('COMPLIMENTARY', 'PER_PERSON', 'FIXED_PACKAGE')),
  amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (amount >= 0),
  valid_from DATE NOT NULL,
  valid_to DATE,
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE booking_food_selections (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  service_date DATE NOT NULL,
  meal_id BIGINT NOT NULL REFERENCES food_meals(id),
  menu_option_id BIGINT NOT NULL REFERENCES food_menu_options(id),
  guest_quantity INTEGER NOT NULL CHECK (guest_quantity >= 0),
  special_instructions TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (booking_id, service_date, meal_id)
);

CREATE TABLE tax_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  tax_name VARCHAR(80) NOT NULL,
  tax_rate NUMERIC(7,4) NOT NULL CHECK (tax_rate BETWEEN 0 AND 100),
  calculation_mode VARCHAR(12) NOT NULL CHECK (calculation_mode IN ('INCLUSIVE', 'EXCLUSIVE')),
  applies_to VARCHAR(30) NOT NULL,
  valid_from DATE NOT NULL,
  valid_to DATE,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE guest_charge_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  rule_name VARCHAR(120) NOT NULL,
  guest_type VARCHAR(20) NOT NULL CHECK (guest_type IN ('ADULT', 'CHILD', 'ANY')),
  included_guest_count INTEGER NOT NULL DEFAULT 0 CHECK (included_guest_count >= 0),
  charge_per_guest NUMERIC(12,2) NOT NULL CHECK (charge_per_guest >= 0),
  valid_from DATE NOT NULL,
  valid_to DATE,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE payments (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id),
  payment_kind payment_kind NOT NULL,
  provider VARCHAR(40) NOT NULL,
  provider_order_id VARCHAR(120),
  provider_payment_id VARCHAR(120),
  idempotency_key VARCHAR(120) NOT NULL UNIQUE,
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  currency CHAR(3) NOT NULL DEFAULT 'INR',
  status payment_status NOT NULL DEFAULT 'INITIATED',
  verified_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (provider, provider_payment_id)
);

CREATE TABLE refunds (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  payment_id BIGINT NOT NULL REFERENCES payments(id),
  provider_refund_id VARCHAR(120),
  idempotency_key VARCHAR(120) NOT NULL UNIQUE,
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  status VARCHAR(20) NOT NULL CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED')),
  reason TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (provider_refund_id)
);

CREATE TABLE booking_payment_schedule (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  payment_component VARCHAR(20) NOT NULL CHECK (payment_component IN ('ADVANCE', 'BALANCE')),
  due_at TIMESTAMPTZ NOT NULL,
  amount_due NUMERIC(12,2) NOT NULL CHECK (amount_due >= 0),
  amount_paid NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (amount_paid >= 0),
  status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
    CHECK (status IN ('PENDING', 'PARTIALLY_PAID', 'PAID', 'OVERDUE', 'WAIVED')),
  CHECK (amount_paid <= amount_due),
  UNIQUE (booking_id, payment_component)
);

CREATE TABLE whatsapp_messages (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  enquiry_id BIGINT NOT NULL REFERENCES enquiries(id) ON DELETE CASCADE,
  provider_message_id VARCHAR(160) UNIQUE,
  direction VARCHAR(10) NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND')),
  message_type VARCHAR(30) NOT NULL,
  message_text TEXT,
  delivery_status VARCHAR(20),
  received_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE enquiry_assignments (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  enquiry_id BIGINT NOT NULL REFERENCES enquiries(id) ON DELETE CASCADE,
  assigned_user_id BIGINT NOT NULL REFERENCES users(id),
  assigned_by_user_id BIGINT REFERENCES users(id),
  assignment_reason TEXT,
  assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  released_at TIMESTAMPTZ
);

CREATE TABLE audit_logs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  actor_user_id BIGINT REFERENCES users(id),
  entity_name VARCHAR(100) NOT NULL,
  entity_id VARCHAR(100) NOT NULL,
  action VARCHAR(30) NOT NULL,
  before_data JSONB,
  after_data JSONB,
  correlation_id VARCHAR(100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
