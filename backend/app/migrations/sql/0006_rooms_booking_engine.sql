-- Phase 2: booking engine (spec C1 phase 2) plus business decisions of 28 Nov 2026
-- (docs/decisions.md). Everything here ADDS to the spec schema; nothing from B6 is removed
-- except the resort-level overlap rule, which the room decision replaces.
--
-- Decision (changes spec A2): the resort has rooms that can be rented separately or all
-- together. Inventory is therefore protected per room instead of per resort.
SET search_path TO resort_app, public;

-- ---------------------------------------------------------------- rooms
CREATE TABLE rooms (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  room_code VARCHAR(20) NOT NULL,
  room_name VARCHAR(80) NOT NULL,
  max_guests INTEGER NOT NULL CHECK (max_guests > 0),
  standard_guest_count INTEGER CHECK (standard_guest_count IS NULL OR standard_guest_count > 0),  -- open item 1: admin-set
  sort_order SMALLINT NOT NULL DEFAULT 0,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (resort_id, room_code),
  CONSTRAINT chk_room_standard CHECK (standard_guest_count IS NULL OR standard_guest_count <= max_guests)
);

-- ---------------------------------------------------------------- per-room inventory
-- One allocation (hold, booking or date block) covers one or more rooms. The rooms are
-- listed here; stay_dates and status are copied from the parent allocation by triggers,
-- so the application cannot make them disagree. The exclusion constraint is the
-- authority against double booking of a room (A5.2, A16-3, A16-20).
CREATE TABLE allocation_rooms (
  allocation_id BIGINT NOT NULL REFERENCES inventory_allocations(id) ON DELETE CASCADE,
  room_id BIGINT NOT NULL REFERENCES rooms(id),
  stay_dates DATERANGE NOT NULL,
  status allocation_status NOT NULL,
  PRIMARY KEY (allocation_id, room_id),
  CONSTRAINT excl_room_overlap EXCLUDE USING GIST (
    room_id WITH =,
    stay_dates WITH &&
  ) WHERE (status IN ('HELD', 'CONFIRMED'))
);

CREATE FUNCTION allocation_rooms_copy_parent() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  SELECT a.stay_dates, a.status INTO NEW.stay_dates, NEW.status
  FROM resort_app.inventory_allocations a WHERE a.id = NEW.allocation_id;
  IF NEW.stay_dates IS NULL THEN
    RAISE EXCEPTION USING MESSAGE = 'allocation does not exist: ' || NEW.allocation_id;
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_allocation_rooms_copy_parent
  BEFORE INSERT ON allocation_rooms
  FOR EACH ROW EXECUTE FUNCTION allocation_rooms_copy_parent();

-- Runs with the owner's rights: the runtime role has no UPDATE on allocation_rooms.
CREATE FUNCTION inventory_allocations_propagate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = resort_app, public AS $$
BEGIN
  UPDATE resort_app.allocation_rooms
     SET status = NEW.status, stay_dates = NEW.stay_dates
   WHERE allocation_id = NEW.id;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_inventory_allocations_propagate
  AFTER UPDATE OF status, stay_dates ON inventory_allocations
  FOR EACH ROW
  WHEN (OLD.status IS DISTINCT FROM NEW.status OR OLD.stay_dates IS DISTINCT FROM NEW.stay_dates)
  EXECUTE FUNCTION inventory_allocations_propagate();

-- The whole-resort rule from spec B6.5 would stop two rooms being let on the same night.
ALTER TABLE inventory_allocations DROP CONSTRAINT inventory_allocations_resort_id_stay_dates_excl;

ALTER TABLE inventory_allocations
  ADD COLUMN client_ip VARCHAR(64),          -- hold-abuse limits per network address (A5.10)
  ADD COLUMN device_id VARCHAR(120);         -- hold-abuse limits per device (A5.10)

CREATE INDEX idx_allocation_rooms_room ON allocation_rooms (room_id) WHERE status IN ('HELD', 'CONFIRMED');
CREATE INDEX idx_allocations_customer_created ON inventory_allocations (customer_id, created_at);
CREATE INDEX idx_allocations_ip_created ON inventory_allocations (client_ip, created_at);

-- ---------------------------------------------------------------- bookings and price lines
ALTER TABLE bookings
  ADD COLUMN whole_resort BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN rounding_adjustment NUMERIC(12,2) NOT NULL DEFAULT 0,      -- D-28: total rounded to nearest 10
  ADD COLUMN price_list_as_of TIMESTAMPTZ,                             -- A9.3 / D-17k: price list used
  ADD COLUMN customer_mobile_verified BOOLEAN NOT NULL DEFAULT FALSE;  -- A5.5: recorded on staff bookings

ALTER TABLE booking_price_lines
  ADD COLUMN room_id BIGINT REFERENCES rooms(id),   -- NULL for whole-resort and booking-level lines
  ADD COLUMN tax_detail JSONB;                      -- A10: tax rules and amounts applied to the line

-- ---------------------------------------------------------------- pricing
-- NULL room_id = whole-resort package rate (used when every room is booked together).
ALTER TABLE pricing_rules
  ADD COLUMN room_id BIGINT REFERENCES rooms(id);

-- ---------------------------------------------------------------- configuration
ALTER TABLE resort_configuration
  ADD COLUMN children_count_in_standard BOOLEAN NOT NULL DEFAULT TRUE,   -- item 9: children use standard places
  ADD COLUMN free_child_max_age SMALLINT
    CHECK (free_child_max_age IS NULL OR free_child_max_age BETWEEN 0 AND 17),  -- item 9: no extra charge at or below
  ADD COLUMN quote_validity_minutes INTEGER NOT NULL DEFAULT 30 CHECK (quote_validity_minutes > 0),  -- A9.2
  ADD COLUMN otp_validity_minutes SMALLINT NOT NULL DEFAULT 5 CHECK (otp_validity_minutes BETWEEN 1 AND 30),
  ADD COLUMN otp_max_attempts SMALLINT NOT NULL DEFAULT 5 CHECK (otp_max_attempts BETWEEN 1 AND 10),
  ADD COLUMN otp_requests_per_mobile_per_hour SMALLINT NOT NULL DEFAULT 5 CHECK (otp_requests_per_mobile_per_hour > 0),
  ADD COLUMN otp_requests_per_ip_per_hour SMALLINT NOT NULL DEFAULT 20 CHECK (otp_requests_per_ip_per_hour > 0),
  ADD COLUMN holds_per_customer_per_day SMALLINT CHECK (holds_per_customer_per_day IS NULL OR holds_per_customer_per_day > 0),
  ADD COLUMN holds_per_ip_per_hour SMALLINT CHECK (holds_per_ip_per_hour IS NULL OR holds_per_ip_per_hour > 0),
  ADD CONSTRAINT chk_rounding_rule CHECK (rounding_rule IS NULL OR rounding_rule IN ('NONE', 'NEAREST_1', 'NEAREST_10'));

-- ---------------------------------------------------------------- OTP verification (A5.5, D-16: OTP only)
CREATE TABLE otp_challenges (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  mobile_e164 VARCHAR(20) NOT NULL,
  code_hash VARCHAR(128) NOT NULL,             -- HMAC of the code; the code itself is never stored
  delivery_channel VARCHAR(12) NOT NULL DEFAULT 'SMS' CHECK (delivery_channel IN ('SMS', 'WHATSAPP')),
  requested_ip VARCHAR(64),
  attempts SMALLINT NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  max_attempts SMALLINT NOT NULL CHECK (max_attempts > 0),
  expires_at TIMESTAMPTZ NOT NULL,
  verified_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (attempts <= max_attempts)
);
CREATE INDEX idx_otp_mobile_created ON otp_challenges (resort_id, mobile_e164, created_at DESC);
CREATE INDEX idx_otp_ip_created ON otp_challenges (requested_ip, created_at);

-- ---------------------------------------------------------------- grants for the runtime role
GRANT SELECT, INSERT, UPDATE ON rooms, otp_challenges TO resort_app_runtime;
GRANT SELECT, INSERT ON allocation_rooms TO resort_app_runtime;   -- status follows the parent via trigger
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;

-- Tax rates are never edited in place: a rate change ends the old rule and adds a new one (A10).
REVOKE UPDATE, DELETE, TRUNCATE ON tax_rules FROM resort_app_runtime;
GRANT UPDATE (valid_to, is_active) ON tax_rules TO resort_app_runtime;

-- Price lines of a booking are a snapshot (B6.6): insert only.
REVOKE UPDATE, DELETE, TRUNCATE ON booking_price_lines FROM resort_app_runtime;
REVOKE UPDATE, DELETE, TRUNCATE ON booking_terms_acceptance FROM resort_app_runtime;
