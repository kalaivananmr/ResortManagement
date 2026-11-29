-- Phase 3: payments (A6, B6.12.5a, B6.12.8, B8.3, B8.12, B8.13) and the decisions of
-- 28 Nov 2026 (docs/decisions.md): balance before check-in or at check-out (item 3),
-- offline balance by UPI and/or cash (D-26), invoice at check-out with GST details set by
-- the administrator (D-27), Razorpay (D-40), automatic refund of a late payment (item 12).
SET search_path TO resort_app, public;

-- ---------------------------------------------------------------- configuration
ALTER TABLE resort_configuration DROP CONSTRAINT resort_configuration_balance_deadline_type_check;
ALTER TABLE resort_configuration
  ADD CONSTRAINT resort_configuration_balance_deadline_type_check CHECK (balance_deadline_type IN
    ('IMMEDIATE', 'HOURS_BEFORE_CHECKIN', 'DAYS_BEFORE_CHECKIN', 'AT_CHECK_OUT', 'CUSTOM')),
  ADD COLUMN offline_balance_methods VARCHAR(10)
    CHECK (offline_balance_methods IN ('UPI', 'CASH', 'UPI_CASH'));   -- D-26; NULL = not accepted

-- Seller details printed on tax invoices (D-27: set by the administrator).
ALTER TABLE resorts
  ADD COLUMN legal_name VARCHAR(200),
  ADD COLUMN gstin VARCHAR(15)
    CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  ADD COLUMN billing_address TEXT,
  ADD COLUMN state_name VARCHAR(60),
  ADD COLUMN invoice_prefix VARCHAR(6) NOT NULL DEFAULT 'LR'
    CHECK (invoice_prefix ~ '^[A-Z0-9]{1,6}$');

-- ---------------------------------------------------------------- refunds
ALTER TABLE refunds DROP CONSTRAINT refunds_status_check;
ALTER TABLE refunds
  ADD CONSTRAINT refunds_status_check
    CHECK (status IN ('PENDING', 'PROCESSING', 'SUCCESS', 'FAILED', 'REJECTED')),
  ADD COLUMN refund_type VARCHAR(20) NOT NULL DEFAULT 'MANUAL'
    CHECK (refund_type IN ('LATE_PAYMENT', 'MANUAL', 'CANCELLATION', 'DATE_CHANGE')),
  ADD CONSTRAINT chk_refund_four_eyes
    CHECK (approved_by_user_id IS NULL OR initiated_by_user_id IS NULL OR approved_by_user_id <> initiated_by_user_id);

-- ---------------------------------------------------------------- invoices
ALTER TABLE invoices
  ADD COLUMN refund_id BIGINT REFERENCES refunds(id),            -- credit note issued for this refund
  ADD COLUMN printed_count INTEGER NOT NULL DEFAULT 0 CHECK (printed_count >= 0);
CREATE UNIQUE INDEX uq_invoice_per_booking ON invoices (booking_id) WHERE document_type = 'INVOICE';

-- ---------------------------------------------------------------- webhooks and reconciliation
CREATE TABLE payment_webhook_events (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  provider VARCHAR(40) NOT NULL,
  event_id VARCHAR(120) NOT NULL,
  event_type VARCHAR(60) NOT NULL,
  signature_valid BOOLEAN NOT NULL,
  outcome VARCHAR(200),
  payload JSONB,                                  -- redacted: no card or bank details
  received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (provider, event_id)                     -- DB-025: a replayed event is ignored
);

CREATE TABLE reconciliation_runs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  settlement_date DATE NOT NULL,
  triggered_by_user_id BIGINT REFERENCES users(id),
  fixed_count INTEGER NOT NULL DEFAULT 0,
  open_count INTEGER NOT NULL DEFAULT 0,
  summary JSONB NOT NULL DEFAULT '{}'::jsonb,
  started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  finished_at TIMESTAMPTZ
);

-- One open item per problem, so rerunning a day adds nothing new (DB-047).
CREATE UNIQUE INDEX uq_recon_item ON payment_reconciliation_items
  (settlement_date, mismatch_type, COALESCE(provider_reference, ''), COALESCE(payment_id, 0), COALESCE(refund_id, 0));

CREATE INDEX idx_payments_order ON payments (provider, provider_order_id);
CREATE INDEX idx_payments_verified ON payments (verified_at);

-- ---------------------------------------------------------------- permissions
INSERT INTO permissions (permission_code, description) VALUES
 ('invoice.issue',     'Issue and reprint tax invoices (at check-out)'),
 ('finance.reconcile', 'Run payment reconciliation and resolve items')
ON CONFLICT (permission_code) DO NOTHING;

-- ---------------------------------------------------------------- grants
GRANT SELECT, INSERT ON payment_webhook_events, reconciliation_runs TO resort_app_runtime;
GRANT UPDATE (outcome) ON payment_webhook_events TO resort_app_runtime;
GRANT UPDATE (finished_at, fixed_count, open_count, summary) ON reconciliation_runs TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;

-- Issued invoices and credit notes are never edited or deleted; only the print counter moves.
REVOKE UPDATE, DELETE, TRUNCATE ON invoices FROM resort_app_runtime;
GRANT UPDATE (printed_count) ON invoices TO resort_app_runtime;
REVOKE DELETE, TRUNCATE ON payments, refunds, payment_links, invoice_sequences FROM resort_app_runtime;
