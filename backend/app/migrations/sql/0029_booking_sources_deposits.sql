-- Change request of 18 Dec 2026 (release 1.11.0):
-- * booking sources: the administrator keeps the list of ways a booking reaches the resort (phone call, WhatsApp,
--   walk-in, ECR Villa, Booking.com, Airbnb, ...). Each source says which channel it counts as and whether the guest
--   is sent a payment link; the staff booking page lists the active sources.
-- * a staff manual discount can be a flat amount as well as a percentage.
-- * the security deposit can be taken when the booking is made or at check-in (amount editable), and is refunded
--   after check-out in cash or by UPI.
SET search_path TO resort_app, public;

CREATE TABLE IF NOT EXISTS booking_sources (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  source_name VARCHAR(60) NOT NULL CHECK (length(trim(source_name)) >= 2),
  channel enquiry_channel NOT NULL CHECK (channel IN ('VOICE', 'WHATSAPP', 'WALK_IN')),
  sends_payment_link BOOLEAN NOT NULL DEFAULT TRUE,
  sort_order SMALLINT NOT NULL DEFAULT 0,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_booking_source_name ON booking_sources (resort_id, lower(source_name));

INSERT INTO booking_sources (resort_id, source_name, channel, sends_payment_link, sort_order)
SELECT r.id, s.n, CAST(s.c AS enquiry_channel), s.l, s.o
  FROM resorts r
 CROSS JOIN (VALUES ('Phone call', 'VOICE', TRUE, 10), ('WhatsApp', 'WHATSAPP', TRUE, 20),
                    ('Walk-in', 'WALK_IN', FALSE, 30), ('ECR Villa', 'VOICE', FALSE, 40),
                    ('Booking.com', 'VOICE', FALSE, 50), ('Airbnb', 'VOICE', FALSE, 60)) AS s(n, c, l, o)
ON CONFLICT DO NOTHING;

ALTER TABLE bookings
  ADD COLUMN IF NOT EXISTS booking_source_id BIGINT REFERENCES booking_sources(id),
  ADD COLUMN IF NOT EXISTS manual_discount_flat NUMERIC(12,2)
    CHECK (manual_discount_flat IS NULL OR manual_discount_flat > 0);

ALTER TABLE security_deposits
  ADD COLUMN IF NOT EXISTS collected_stage VARCHAR(10) NOT NULL DEFAULT 'CHECK_IN'
    CHECK (collected_stage IN ('BOOKING', 'CHECK_IN')),
  ADD COLUMN IF NOT EXISTS refund_method payment_method CHECK (refund_method IS NULL OR refund_method IN ('CASH', 'UPI')),
  ADD COLUMN IF NOT EXISTS refund_reference VARCHAR(120);

GRANT SELECT, INSERT ON booking_sources TO resort_app_runtime;
GRANT UPDATE (source_name, channel, sends_payment_link, sort_order, is_active, updated_at) ON booking_sources
  TO resort_app_runtime;
GRANT UPDATE (refund_method, refund_reference) ON security_deposits TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
