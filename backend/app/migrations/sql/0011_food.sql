-- Phase 6: food (A8, B6.8, B6.12.7) with the decisions of 28 Nov 2026 (docs/decisions.md):
-- item 6 per-person pricing; item 7 deadline and late-change approval set by the administrator;
-- D-31 meals on arrival/departure days set by the administrator; D-32 no choice by the deadline =
-- no food service; D-33 one option per meal per date (the existing UNIQUE (booking, date, meal) stays);
-- item 5 food refunded in full on cancellation.
SET search_path TO resort_app, public;

ALTER TABLE resort_configuration
  ADD COLUMN food_late_change_allowed BOOLEAN NOT NULL DEFAULT TRUE;   -- item 7: can late changes be approved

-- Selections change in place (one row per booking, date and meal - D-33); a removed meal keeps its row
-- with 0 persons so an approved late change (food_selection_overrides) still points at it.
ALTER TABLE booking_food_selections
  ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD COLUMN updated_by_user_id BIGINT REFERENCES users(id);
CREATE INDEX idx_food_selections_date ON booking_food_selections (service_date, meal_id) WHERE guest_quantity > 0;

-- Food price history (B6.12.6a): one current price per option for any date.
CREATE INDEX idx_food_pricing_asof ON food_pricing_rules (menu_option_id, recorded_at, superseded_at);

REVOKE DELETE, TRUNCATE ON booking_food_selections, food_selection_overrides FROM resort_app_runtime;
REVOKE UPDATE, DELETE, TRUNCATE ON food_selection_overrides FROM resort_app_runtime;
REVOKE DELETE, TRUNCATE ON food_meals, food_menu_options FROM resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
