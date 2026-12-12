-- Change request of 11 Dec 2026: the administrator adds and removes the heads of expense and of other income
-- (Resort configuration > Account categories), instead of the fixed list of migration 0021. Other income (hall rent,
-- produce sold...) is entered like an expense and counts in the profit with the guests' payments.
SET search_path TO resort_app, public;

CREATE TABLE account_categories (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  kind VARCHAR(10) NOT NULL CHECK (kind IN ('EXPENSE', 'INCOME')),
  code VARCHAR(20) NOT NULL CHECK (code ~ '^[A-Z0-9_]+$'),
  label VARCHAR(60) NOT NULL,
  in_profit BOOLEAN NOT NULL DEFAULT TRUE,      -- FALSE: shown apart and not taken off profit (asset purchases)
  needs_note BOOLEAN NOT NULL DEFAULT FALSE,    -- the entry must say what it was
  is_active BOOLEAN NOT NULL DEFAULT TRUE,      -- FALSE: removed, but entries made under it keep it
  sort_order INT NOT NULL DEFAULT 100,
  created_by_user_id BIGINT REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (resort_id, kind, code),
  CHECK (kind = 'EXPENSE' OR in_profit)
);

-- The heads used so far, for every resort.
INSERT INTO account_categories (resort_id, kind, code, label, in_profit, needs_note, sort_order)
SELECT r.id, 'EXPENSE', v.code, v.label, v.in_profit, v.needs_note, v.sort_order
  FROM resorts r, (VALUES ('EB', 'Electricity (EB)', TRUE, FALSE, 10), ('MAINTENANCE', 'Maintenance', TRUE, FALSE, 20),
                          ('FOOD', 'Food', TRUE, FALSE, 30), ('GROCERY', 'Grocery', TRUE, FALSE, 40),
                          ('SALARY', 'Salary', TRUE, FALSE, 50), ('BANK_CHARGES', 'Bank & gateway charges', TRUE, FALSE, 60),
                          ('OTHER', 'Other expenses', TRUE, TRUE, 90), ('ASSET', 'Asset purchase', FALSE, TRUE, 95))
       AS v(code, label, in_profit, needs_note, sort_order)
ON CONFLICT DO NOTHING;
INSERT INTO account_categories (resort_id, kind, code, label, needs_note, sort_order)
SELECT r.id, 'INCOME', 'OTHER', 'Other income', TRUE, 90 FROM resorts r
ON CONFLICT DO NOTHING;

-- Expense heads now come from account_categories (checked by the application).
ALTER TABLE expenses DROP CONSTRAINT IF EXISTS expenses_category_check;

CREATE TABLE incomes (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  income_date DATE NOT NULL,
  category VARCHAR(20) NOT NULL,
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  received_from VARCHAR(120),
  payment_mode VARCHAR(10) NOT NULL CHECK (payment_mode IN ('CASH', 'UPI', 'BANK', 'CARD', 'CHEQUE')),
  reference VARCHAR(80),
  note VARCHAR(300),
  created_by_user_id BIGINT NOT NULL REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  voided_at TIMESTAMPTZ,
  voided_by_user_id BIGINT REFERENCES users(id),
  void_reason VARCHAR(300),
  CHECK ((voided_at IS NULL) = (void_reason IS NULL) AND (voided_at IS NULL) = (voided_by_user_id IS NULL))
);
CREATE INDEX idx_incomes_date ON incomes (resort_id, income_date) WHERE voided_at IS NULL;

GRANT SELECT, INSERT, DELETE ON account_categories TO resort_app_runtime;
GRANT UPDATE (label, in_profit, needs_note, is_active, sort_order) ON account_categories TO resort_app_runtime;
GRANT SELECT, INSERT ON incomes TO resort_app_runtime;
GRANT UPDATE (voided_at, voided_by_user_id, void_reason) ON incomes TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
