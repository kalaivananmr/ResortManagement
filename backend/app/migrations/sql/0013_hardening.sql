-- Phase 8: customer app, remaining reports, privacy and retention, hardening (A19, A20, A21, B11) with the
-- decisions of 28-29 Nov 2026 (docs/decisions.md): D-13 bulk/single, whole resort/single room; D-14 agencies are
-- ordinary customers; D-34 discounts with a maximum percentage per discount set by the administrator; D-37 RPO and
-- RTO 30 minutes; D-38 bookings up to 120 days ahead and personal data kept for an admin-set number of years and
-- months; D-39 walk-in is a separate channel.
SET search_path TO resort_app, public;

-- D-38: how long personal data is kept after a customer's last stay or contact (NULL = not set: nothing purged).
-- D-34: the most a staff member may take off as a manual discount (NULL = staff manual discounts off).
ALTER TABLE resort_configuration
  ADD COLUMN personal_data_retention_years SMALLINT CHECK (personal_data_retention_years BETWEEN 0 AND 20),
  ADD COLUMN personal_data_retention_months SMALLINT CHECK (personal_data_retention_months BETWEEN 0 AND 11),
  ADD COLUMN manual_discount_max_percent NUMERIC(5,2)
    CHECK (manual_discount_max_percent IS NULL OR (manual_discount_max_percent > 0 AND manual_discount_max_percent <= 100)),
  ADD CONSTRAINT chk_retention_period CHECK (
    (personal_data_retention_years IS NULL) = (personal_data_retention_months IS NULL)
    AND (personal_data_retention_years IS NULL
         OR personal_data_retention_years * 12 + personal_data_retention_months > 0));

-- D-34 (B6.12.11, created now that D-34 puts discounts in scope), plus the administrator's maximum percentage.
CREATE TABLE discount_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  code VARCHAR(40),
  discount_type VARCHAR(12) NOT NULL CHECK (discount_type IN ('PERCENT', 'FIXED')),
  value NUMERIC(12,2) NOT NULL CHECK (value > 0),
  valid_from DATE NOT NULL,
  valid_to DATE,
  max_uses INTEGER,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (resort_id, code)
);
ALTER TABLE discount_rules
  ADD COLUMN rule_name VARCHAR(120) NOT NULL DEFAULT 'Discount',
  ADD COLUMN kind VARCHAR(12) NOT NULL DEFAULT 'PROMO_CODE' CHECK (kind IN ('PROMO_CODE', 'AUTOMATIC')),
  ADD COLUMN max_percent NUMERIC(5,2) NOT NULL DEFAULT 10 CHECK (max_percent > 0 AND max_percent <= 100),
  ADD COLUMN min_nights SMALLINT CHECK (min_nights IS NULL OR min_nights > 0),
  ADD COLUMN created_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD CONSTRAINT chk_discount_code CHECK ((kind = 'PROMO_CODE') = (code IS NOT NULL)),
  ADD CONSTRAINT chk_discount_percent_cap CHECK (discount_type <> 'PERCENT' OR value <= max_percent),
  ADD CONSTRAINT chk_discount_dates CHECK (valid_to IS NULL OR valid_to >= valid_from),
  ADD CONSTRAINT chk_discount_max_uses CHECK (max_uses IS NULL OR max_uses > 0);
CREATE UNIQUE INDEX uq_discount_code_ci ON discount_rules (resort_id, upper(code)) WHERE code IS NOT NULL;

-- The discount kept with the booking's price snapshot (A9, A9.1).
ALTER TABLE bookings
  ADD COLUMN discount_rule_id BIGINT REFERENCES discount_rules(id),
  ADD COLUMN discount_code VARCHAR(40),
  ADD COLUMN manual_discount_percent NUMERIC(5,2)
    CHECK (manual_discount_percent IS NULL OR (manual_discount_percent > 0 AND manual_discount_percent <= 100)),
  ADD COLUMN manual_discount_reason VARCHAR(300),
  ADD COLUMN discount_by_user_id BIGINT REFERENCES users(id);
CREATE INDEX idx_bookings_discount_rule ON bookings (discount_rule_id) WHERE discount_rule_id IS NOT NULL;
-- Each stay line keeps its own reduction; line_total stays the amount charged (never negative).
ALTER TABLE booking_price_lines
  ADD COLUMN discount_amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (discount_amount >= 0);

-- A20: requests to see, correct or delete data, or withdraw consent, and how each was handled.
ALTER TABLE data_subject_requests
  ADD COLUMN channel enquiry_channel NOT NULL DEFAULT 'WEB',
  ADD COLUMN details TEXT,
  ADD COLUMN due_at TIMESTAMPTZ,
  ADD COLUMN recorded_by_user_id BIGINT REFERENCES users(id);
CREATE INDEX idx_dsr_open ON data_subject_requests (status, received_at);

-- D-38 retention runs, and the backup / restore record required by A19 and B11.1 (D-37).
CREATE TABLE retention_runs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  cutoff_date DATE NOT NULL,
  customers_anonymised INTEGER NOT NULL DEFAULT 0,
  ran_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE backup_runs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind VARCHAR(20) NOT NULL CHECK (kind IN ('BASE_BACKUP', 'RESTORE_TEST')),
  started_at TIMESTAMPTZ NOT NULL,
  finished_at TIMESTAMPTZ NOT NULL,
  succeeded BOOLEAN NOT NULL,
  details JSONB NOT NULL DEFAULT '{}'::jsonb
);
-- B11.1 alerts: rejected webhook signatures (DB-026 "rejected and alerted") and similar events.
CREATE TABLE security_events (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  event_type VARCHAR(40) NOT NULL,
  source VARCHAR(60) NOT NULL,
  details JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_security_events_time ON security_events (created_at DESC);

INSERT INTO permissions (permission_code, description) VALUES
 ('privacy.manage',  'Handle customers'' requests to see, correct or delete their data'),
 ('discount.manage', 'Create and change discounts and promo codes'),
 ('discount.manual', 'Give a manual discount on a phone or walk-in booking, up to the set maximum'),
 ('system.health',   'View system health, backups and alerts')
ON CONFLICT (permission_code) DO NOTHING;

-- The application role: least privilege on the new tables (backups are recorded by the migration role's scripts).
GRANT SELECT, INSERT, UPDATE ON discount_rules TO resort_app_runtime;
GRANT SELECT, INSERT ON retention_runs, security_events TO resort_app_runtime;
GRANT SELECT ON backup_runs TO resort_app_runtime;
REVOKE UPDATE, DELETE, TRUNCATE ON retention_runs, backup_runs, security_events FROM resort_app_runtime;
REVOKE DELETE, TRUNCATE ON data_subject_requests, discount_rules FROM resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
