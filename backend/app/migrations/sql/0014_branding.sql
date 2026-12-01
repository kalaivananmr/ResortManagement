-- Branding: the administrator picks the application's main colour; every page (staff, guest, login) uses it.
SET search_path TO resort_app, public;

ALTER TABLE resorts
  ADD COLUMN brand_color CHAR(7) NOT NULL DEFAULT '#1d5c55'
    CONSTRAINT chk_brand_color CHECK (brand_color ~ '^#[0-9a-f]{6}$');
