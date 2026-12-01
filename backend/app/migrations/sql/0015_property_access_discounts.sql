-- Version 1.1 change requests (1 Dec 2026):
--  CR-1 room types (size, persons per room, number of rooms) and the whole-property type and capacity;
--  CR-2 user access configuration: the administrator grants or removes each menu for each user;
--  CR-3 property details: UPI IDs (up to 9) next to the name, address and GST already held on resorts;
--  CR-4 discount codes generated for one mobile number, with an expiry date.
SET search_path TO resort_app, public;

-- ---------------------------------------------------------------- CR-1 room types
CREATE TABLE room_types (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  type_name VARCHAR(60) NOT NULL,
  description VARCHAR(300),
  size_sqft INTEGER CHECK (size_sqft IS NULL OR size_sqft BETWEEN 1 AND 100000),
  max_guests INTEGER NOT NULL CHECK (max_guests BETWEEN 1 AND 50),           -- persons per room of this type
  standard_guest_count INTEGER CHECK (standard_guest_count IS NULL OR standard_guest_count > 0),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT chk_room_type_standard CHECK (standard_guest_count IS NULL OR standard_guest_count <= max_guests)
);
CREATE UNIQUE INDEX uq_room_type_name_ci ON room_types (resort_id, lower(type_name));

-- A room takes its type's size and capacity when it is added; both can then be set per room.
ALTER TABLE rooms
  ADD COLUMN room_type_id BIGINT REFERENCES room_types(id),
  ADD COLUMN size_sqft INTEGER CHECK (size_sqft IS NULL OR size_sqft BETWEEN 1 AND 100000);
CREATE INDEX idx_rooms_type ON rooms (room_type_id);

-- Existing rooms get a "Standard room" type so every room has one.
INSERT INTO room_types (resort_id, type_name, max_guests, standard_guest_count)
SELECT resort_id, 'Standard room', max(max_guests), min(standard_guest_count)
  FROM rooms GROUP BY resort_id;
UPDATE rooms r SET room_type_id = t.id FROM room_types t WHERE t.resort_id = r.resort_id AND r.room_type_id IS NULL;

-- Whole-property booking: what the property is called ("Villa", "Resort", ...) and how many guests it takes
-- (NULL = the sum of the rooms' capacities).
ALTER TABLE resorts
  ADD COLUMN property_type VARCHAR(40) NOT NULL DEFAULT 'Resort'
    CONSTRAINT chk_property_type CHECK (length(btrim(property_type)) > 0),
  ADD COLUMN whole_property_capacity INTEGER
    CONSTRAINT chk_whole_capacity CHECK (whole_property_capacity IS NULL OR whole_property_capacity BETWEEN 1 AND 500),
  -- CR-3: UPI IDs shown to guests for paying at the resort, [{"upi_id": "...", "label": "..."}], at most 9.
  ADD COLUMN upi_ids JSONB NOT NULL DEFAULT '[]'::jsonb
    CONSTRAINT chk_upi_ids CHECK (jsonb_typeof(upi_ids) = 'array' AND jsonb_array_length(upi_ids) <= 9);

-- ---------------------------------------------------------------- CR-2 user access configuration
-- One row per user and menu where the administrator has changed the role default. granted = TRUE adds the
-- menu (and the permissions it needs); FALSE removes it. No row = the role decides.
CREATE TABLE user_menu_access (
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  menu_code VARCHAR(40) NOT NULL,
  granted BOOLEAN NOT NULL,
  updated_by_user_id BIGINT REFERENCES users(id),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (user_id, menu_code)
);

-- ---------------------------------------------------------------- CR-4 mobile-bound, expiring discount codes
ALTER TABLE discount_rules
  ADD COLUMN customer_mobile_e164 VARCHAR(20)
    CONSTRAINT chk_discount_mobile CHECK (customer_mobile_e164 IS NULL OR customer_mobile_e164 ~ '^\+[1-9][0-9]{7,14}$'),
  ADD COLUMN expires_on DATE,                    -- last day the code can be used (resort's local date)
  ADD COLUMN generated BOOLEAN NOT NULL DEFAULT FALSE,
  ADD CONSTRAINT chk_discount_mobile_code CHECK (customer_mobile_e164 IS NULL OR kind = 'PROMO_CODE');
CREATE INDEX idx_discount_rules_mobile ON discount_rules (customer_mobile_e164) WHERE customer_mobile_e164 IS NOT NULL;

-- ---------------------------------------------------------------- grants for the runtime role
GRANT SELECT, INSERT, UPDATE ON room_types TO resort_app_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON user_menu_access TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
