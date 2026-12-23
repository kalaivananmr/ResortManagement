-- Change request of 10 Dec 2026: simple accounts. Income is worked out from the booking payments; expenses are
-- entered by the accountant or the administrator under a few fixed heads. Monthly profit or loss and a summary for
-- the financial year (1 April - 31 March). Design: docs/designs/accounts.md
SET search_path TO resort_app, public;

CREATE TABLE expenses (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  expense_date DATE NOT NULL,
  category VARCHAR(20) NOT NULL
    CHECK (category IN ('EB', 'MAINTENANCE', 'FOOD', 'GROCERY', 'SALARY', 'BANK_CHARGES', 'OTHER', 'ASSET')),
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  paid_to VARCHAR(120),
  payment_mode VARCHAR(10) NOT NULL CHECK (payment_mode IN ('CASH', 'UPI', 'BANK', 'CARD', 'CHEQUE')),
  bill_reference VARCHAR(80),
  note VARCHAR(300),
  created_by_user_id BIGINT NOT NULL REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  voided_at TIMESTAMPTZ,
  voided_by_user_id BIGINT REFERENCES users(id),
  void_reason VARCHAR(300),
  CHECK (category <> 'OTHER' OR note IS NOT NULL),
  CHECK ((voided_at IS NULL) = (void_reason IS NULL) AND (voided_at IS NULL) = (voided_by_user_id IS NULL))
);
CREATE INDEX idx_expenses_date ON expenses (resort_id, expense_date) WHERE voided_at IS NULL;

INSERT INTO permissions (permission_code, description) VALUES
 ('accounts.manage', 'See income, enter expenses and see the monthly and yearly profit or loss')
ON CONFLICT (permission_code) DO NOTHING;
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r, permissions p
 WHERE r.role_code IN ('ACCOUNTS', 'ADMIN') AND p.permission_code = 'accounts.manage'
ON CONFLICT DO NOTHING;

-- Mistakes are voided (with a reason), never edited or deleted.
GRANT SELECT, INSERT ON expenses TO resort_app_runtime;
GRANT UPDATE (voided_at, voided_by_user_id, void_reason) ON expenses TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
