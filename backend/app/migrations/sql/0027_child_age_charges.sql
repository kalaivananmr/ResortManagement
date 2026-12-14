-- Change request of 14 Dec 2026: children are charged by age band (release 1.8.0).
-- Each band gives an age range and the charge per child per night when the child needs an extra bed
-- (is above the standard occupancy). A charge of 0 makes the band free: those children never count as
-- extra guests. Children older than the configuration's child maximum age are adults. With no band set,
-- the older rule applies (free up to "children free up to age", the CHILD extra-guest charge above it).
-- Rows are never edited: a change closes the row (superseded_at) and adds a new one, like the price list.
SET search_path TO resort_app, public;

CREATE TABLE IF NOT EXISTS child_age_charges (
  id               BIGSERIAL PRIMARY KEY,
  resort_id        BIGINT NOT NULL REFERENCES resorts(id),
  age_from         SMALLINT NOT NULL CHECK (age_from BETWEEN 0 AND 17),
  age_to           SMALLINT NOT NULL CHECK (age_to BETWEEN 0 AND 17),
  charge_per_night NUMERIC(12,2) NOT NULL CHECK (charge_per_night >= 0),
  label            VARCHAR(80),
  is_active        BOOLEAN NOT NULL DEFAULT TRUE,
  recorded_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  superseded_at    TIMESTAMPTZ,
  supersedes_id    BIGINT REFERENCES child_age_charges(id),
  CHECK (age_to >= age_from)
);
CREATE INDEX IF NOT EXISTS ix_child_age_charges_resort ON child_age_charges (resort_id, superseded_at);

GRANT SELECT, INSERT ON child_age_charges TO resort_app_runtime;
GRANT UPDATE (superseded_at) ON child_age_charges TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
