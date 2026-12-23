SET search_path TO resort_app, public;

-- Change request of 12 Dec 2026 (third): staff other than administrators sign in with a user name and password kept
-- by the booking service itself (no Keycloak account). New staff start with the default password, which they can
-- change; the administrator can set it back to the default. Administrators still sign in through Keycloak.
ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(40);
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS ux_users_username ON users (resort_id, lower(username)) WHERE username IS NOT NULL;
