-- Phase 5: operations (A5.9, A11, A21) with the decisions of 28-29 Nov 2026 (docs/decisions.md):
-- D-20 a copy of the guest's photo ID is stored, for a period set by the administrator;
-- D-21 staff mark a no-show by hand from a late-arrival reminder, no refund;
-- D-22 late check-out / early check-in by availability, charge set by the administrator;
-- D-23 security deposit set by the administrator;
-- GST on the date-change fee (and other service charges) configurable.
SET search_path TO resort_app, public;

ALTER TABLE resort_configuration
  ADD COLUMN service_charges_taxable BOOLEAN NOT NULL DEFAULT FALSE,     -- change fee, early/late charges
  ADD COLUMN early_checkin_charge NUMERIC(12,2) CHECK (early_checkin_charge IS NULL OR early_checkin_charge >= 0),
  ADD COLUMN late_checkout_charge NUMERIC(12,2) CHECK (late_checkout_charge IS NULL OR late_checkout_charge >= 0),
  ADD COLUMN security_deposit_amount NUMERIC(12,2) CHECK (security_deposit_amount IS NULL OR security_deposit_amount > 0),
  ADD COLUMN id_copy_retention_days INTEGER CHECK (id_copy_retention_days IS NULL OR id_copy_retention_days > 0),
  ADD COLUMN late_arrival_alert_hours SMALLINT NOT NULL DEFAULT 2 CHECK (late_arrival_alert_hours >= 0);

-- Staff enquiry screen (A11).
ALTER TABLE enquiries
  ADD COLUMN adults SMALLINT CHECK (adults IS NULL OR adults >= 0),
  ADD COLUMN child_ages JSONB,
  ADD COLUMN room_ids JSONB,
  ADD COLUMN whole_resort BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN food_requirements TEXT,
  ADD COLUMN availability_result VARCHAR(200),
  ADD COLUMN quoted_total NUMERIC(12,2),
  ADD COLUMN quoted_at TIMESTAMPTZ,
  ADD COLUMN follow_up_at TIMESTAMPTZ,
  ADD COLUMN remarks TEXT;
ALTER TABLE enquiries DROP CONSTRAINT IF EXISTS chk_enquiry_status;
ALTER TABLE enquiries ADD CONSTRAINT chk_enquiry_status CHECK
  (enquiry_status IN ('OPEN', 'QUOTED', 'FOLLOW_UP', 'CONVERTED', 'LOST', 'CLOSED'));

-- Encrypted copies of guests' photo IDs (D-20); content is wiped after the retention period.
CREATE TABLE guest_id_documents (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_guest_id BIGINT NOT NULL REFERENCES booking_guests(id),
  content_type VARCHAR(60) NOT NULL CHECK (content_type IN ('image/jpeg', 'image/png', 'application/pdf')),
  encrypted_content BYTEA,                      -- NULL once purged
  size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 5242880),
  uploaded_by_user_id BIGINT NOT NULL REFERENCES users(id),
  uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  delete_after TIMESTAMPTZ NOT NULL,
  purged_at TIMESTAMPTZ,
  CHECK ((purged_at IS NULL) = (encrypted_content IS NOT NULL))
);
CREATE INDEX idx_id_docs_purge ON guest_id_documents (delete_after) WHERE purged_at IS NULL;

-- Security deposits (D-23): held money, kept apart from the booking's payments and the tax invoice.
CREATE TABLE security_deposits (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL UNIQUE REFERENCES bookings(id),
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  method payment_method NOT NULL CHECK (method IN ('CASH', 'UPI')),
  reference VARCHAR(120),
  collected_by_user_id BIGINT NOT NULL REFERENCES users(id),
  collected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  status VARCHAR(10) NOT NULL DEFAULT 'HELD' CHECK (status IN ('HELD', 'RETURNED')),
  deduction NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (deduction >= 0),
  deduction_reason TEXT,
  returned_by_user_id BIGINT REFERENCES users(id),
  returned_at TIMESTAMPTZ,
  CHECK (deduction <= amount),
  CHECK (deduction = 0 OR deduction_reason IS NOT NULL),
  CHECK ((status = 'RETURNED') = (returned_at IS NOT NULL))
);

-- Extra services and guest-count changes are recorded as amendments too.
ALTER TABLE booking_amendments DROP CONSTRAINT booking_amendments_amendment_type_check;
ALTER TABLE booking_amendments ADD CONSTRAINT booking_amendments_amendment_type_check
  CHECK (amendment_type IN ('DATES', 'GUESTS', 'FOOD', 'CONTACT', 'EARLY_CHECKIN', 'LATE_CHECKOUT'));

INSERT INTO permissions (permission_code, description) VALUES
 ('checkin.override', 'Allow check-in while a balance due before check-in is unpaid (manager exception)'),
 ('id_document.view', 'View stored copies of guests'' photo IDs')
ON CONFLICT (permission_code) DO NOTHING;

GRANT SELECT, INSERT ON guest_id_documents, security_deposits TO resort_app_runtime;
GRANT UPDATE (encrypted_content, purged_at) ON guest_id_documents TO resort_app_runtime;
GRANT UPDATE (status, deduction, deduction_reason, returned_by_user_id, returned_at) ON security_deposits TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
