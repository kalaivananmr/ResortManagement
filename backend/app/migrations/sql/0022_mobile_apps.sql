-- Change request of 10 Dec 2026: two Android apps without a sign-in. Each app carries a key built into the APK;
-- the server keeps only its SHA-256 hash. One active key per app; a leaked key is switched off (revoked) by the
-- administrator and a new APK is built with a new key.
--   OWNER      - every menu except Administration
--   FRONT_DESK - check-in / check-out, food bill, bill, cash and UPI received, expenses; nothing else
SET search_path TO resort_app, public;

CREATE TABLE app_keys (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  app_code VARCHAR(20) NOT NULL CHECK (app_code IN ('OWNER', 'FRONT_DESK')),
  user_id BIGINT NOT NULL REFERENCES users(id),
  key_hash CHAR(64) NOT NULL UNIQUE,
  key_hint VARCHAR(8) NOT NULL,
  created_by_user_id BIGINT REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  revoked_at TIMESTAMPTZ,
  revoked_by_user_id BIGINT REFERENCES users(id),
  last_used_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX uq_app_keys_active ON app_keys (resort_id, app_code) WHERE revoked_at IS NULL;

INSERT INTO permissions (permission_code, description) VALUES
 ('expenses.enter', 'Enter day-to-day expenses (without seeing income or profit)')
ON CONFLICT (permission_code) DO NOTHING;
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r, permissions p
 WHERE r.role_code = 'ADMIN' AND p.permission_code = 'expenses.enter'
ON CONFLICT DO NOTHING;

GRANT SELECT, INSERT ON app_keys TO resort_app_runtime;
GRANT UPDATE (revoked_at, revoked_by_user_id, last_used_at) ON app_keys TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
