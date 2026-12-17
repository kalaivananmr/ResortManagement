-- Change request of 14 Dec 2026 (second): an enquiry can be for a corporate day outing as well as a whole-villa
-- stay (release 1.9.0). NULL = a stay; 'CORPORATE' = the corporate package (one day, persons in "adults").
SET search_path TO resort_app, public;

ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS package VARCHAR(20);
ALTER TABLE enquiries DROP CONSTRAINT IF EXISTS chk_enquiry_package;
ALTER TABLE enquiries ADD CONSTRAINT chk_enquiry_package CHECK (package IS NULL OR package = 'CORPORATE');
