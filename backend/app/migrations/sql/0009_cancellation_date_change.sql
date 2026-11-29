-- Phase 4: cancellation and date change (A5.6, A5.7, A7, B8.4, B8.5) with the decisions of
-- 28-29 Nov 2026 (docs/decisions.md): tiers 100/75/50/25 admin-set, no cancellation after
-- check-in (item 4); refund = tier percentage of the stay charges + food in full, never the advance (item 5);
-- resort cancellation refunds a fully paid booking by a configured percentage (D-18); all refunds need
-- Administrator approval (D-29); date-change horizon counted from the booking date (D-17g); a new
-- night with no original rate needs a price entered by the administrator (D-17l).
SET search_path TO resort_app, public;

ALTER TABLE resort_configuration
  ADD COLUMN resort_cancel_refund_percent NUMERIC(5,2) NOT NULL DEFAULT 100
    CHECK (resort_cancel_refund_percent BETWEEN 0 AND 100);              -- D-18

-- Price lines are insert-only; a date change writes a new set linked to its amendment.
-- The current price of a booking is the set with the latest amendment (NULL = original).
ALTER TABLE booking_price_lines
  ADD COLUMN amendment_id BIGINT REFERENCES booking_amendments(id);
CREATE INDEX idx_price_lines_booking_amendment ON booking_price_lines (booking_id, amendment_id);

-- Guest requests (A7.6, A5.6: guests ask; employees act) are kept as enquiries linked to the booking.
ALTER TABLE enquiries
  ADD COLUMN booking_id BIGINT REFERENCES bookings(id),
  ADD COLUMN request_type VARCHAR(20)
    CHECK (request_type IS NULL OR request_type IN ('CANCEL', 'DATE_CHANGE', 'OTHER'));

-- Amendment history is never rewritten.
REVOKE UPDATE, DELETE, TRUNCATE ON booking_amendments FROM resort_app_runtime;
REVOKE DELETE, TRUNCATE ON cancellation_policies, cancellation_policy_tiers FROM resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
