-- Change requests of 4 Dec 2026:
--  CR-6 room split is a configuration choice: rooms are let separately only when the administrator switches it on;
--       otherwise every booking is for the whole property (villa).
--  CR-7 the advance is a flat amount or a percentage of the total payable.
SET search_path TO resort_app, public;

ALTER TABLE resort_configuration
  ADD COLUMN rooms_bookable_separately BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN advance_type VARCHAR(10) NOT NULL DEFAULT 'FLAT'
    CONSTRAINT chk_advance_type CHECK (advance_type IN ('FLAT', 'PERCENT')),
  ADD CONSTRAINT chk_advance_percent CHECK (advance_type <> 'PERCENT' OR (advance_amount > 0 AND advance_amount <= 100));
