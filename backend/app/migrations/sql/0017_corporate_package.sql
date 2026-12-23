-- Change requests of 8 Dec 2026:
--  CR-8  Corporate package: a day outing for a group that takes the whole villa for one day. Price per person
--        (food included), minimum and maximum persons, its own check-in and check-out times, its own alcohol rule
--        and its own terms and conditions (sent on WhatsApp and email when the booking is confirmed).
--        A day outing on date D is stored as check-in D, check-out D + 1, so the villa is blocked for that day
--        by the same per-night inventory as every other booking; screens show it as a day outing.
SET search_path TO resort_app, public;

ALTER TABLE resort_configuration
  ADD COLUMN corporate_enabled BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN corporate_rate_per_person NUMERIC(12,2) CHECK (corporate_rate_per_person > 0),
  ADD COLUMN corporate_min_persons SMALLINT CHECK (corporate_min_persons > 0),
  ADD COLUMN corporate_max_persons SMALLINT CHECK (corporate_max_persons > 0),
  ADD COLUMN corporate_check_in_time TIME,
  ADD COLUMN corporate_check_out_time TIME,
  ADD COLUMN corporate_alcohol_policy VARCHAR(20)
    CHECK (corporate_alcohol_policy IN ('OUTSIDE_ALLOWED', 'NOT_PERMITTED')),
  ADD CONSTRAINT chk_corporate_persons CHECK (corporate_min_persons IS NULL OR corporate_max_persons IS NULL
                                              OR corporate_max_persons >= corporate_min_persons),
  ADD CONSTRAINT chk_corporate_times CHECK (corporate_check_in_time IS NULL OR corporate_check_out_time IS NULL
                                            OR corporate_check_out_time > corporate_check_in_time),
  ADD CONSTRAINT chk_corporate_complete CHECK (NOT corporate_enabled OR (corporate_rate_per_person IS NOT NULL
      AND corporate_min_persons IS NOT NULL AND corporate_max_persons IS NOT NULL
      AND corporate_check_in_time IS NOT NULL AND corporate_check_out_time IS NOT NULL
      AND corporate_alcohol_policy IS NOT NULL));

-- The agreed starting values (the administrator can change them; the package stays off until switched on).
UPDATE resort_configuration SET corporate_rate_per_person = 1800, corporate_check_in_time = TIME '09:00',
       corporate_check_out_time = TIME '18:00', corporate_alcohol_policy = 'NOT_PERMITTED';

ALTER TABLE bookings
  ADD COLUMN package_code VARCHAR(20) CHECK (package_code IN ('CORPORATE'));

ALTER TABLE terms_versions DROP CONSTRAINT terms_versions_document_type_check;
ALTER TABLE terms_versions ADD CONSTRAINT terms_versions_document_type_check
  CHECK (document_type IN ('TERMS', 'HOUSE_RULES', 'PRIVACY_NOTICE', 'CORPORATE_TERMS'));

-- The corporate package is taxed by its own tax rules (the administrator sets the rate with the accountant).
ALTER TABLE tax_rules DROP CONSTRAINT chk_tax_applies;
ALTER TABLE tax_rules ADD CONSTRAINT chk_tax_applies
  CHECK (applies_to IN ('ACCOMMODATION', 'FOOD', 'GUEST_CHARGE', 'SERVICE', 'CORPORATE', 'ALL'));

-- A first version of the corporate terms, so the booking pages work at once. The administrator edits it under
-- Terms & policies (a new version); the {{...}} values come from the Configuration page.
INSERT INTO terms_versions (resort_id, document_type, version_label, content, effective_from)
SELECT id, 'CORPORATE_TERMS', 'v1', $T$Corporate package - terms and conditions

1. The corporate package is a day outing. The whole {{resort_name}} is reserved for your group on the booked day, from {{corporate_check_in_time}} to {{corporate_check_out_time}}. There is no overnight stay.
2. The price is {{corporate_rate_per_person}} per person for the day, food included, plus applicable taxes.
3. The booking is for at least {{corporate_min_persons}} and at most {{corporate_max_persons}} persons.
4. Alcohol: {{corporate_alcohol_rule}}
5. The group leader is responsible for the conduct of the group and for any damage to the property.
6. Payments, cancellations and refunds follow the resort's booking terms.
$T$, now()
  FROM resorts;
