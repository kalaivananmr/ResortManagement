SET search_path TO resort_app, public;

-- Change request of 12 Dec 2026 (second): on WhatsApp the guest pays the villa's UPI ID by the QR code and sends
-- the screenshot. The screenshot is kept with the payment it proves, the UPI reference is read from it, and the
-- resort's own WhatsApp number is asked "payment received? Yes / No". Yes confirms the booking.
ALTER TABLE resorts ADD COLUMN IF NOT EXISTS payment_check_mobile VARCHAR(20);

CREATE TABLE IF NOT EXISTS payment_proofs (
  id BIGSERIAL PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  booking_id BIGINT NOT NULL REFERENCES bookings(id),
  payment_id BIGINT REFERENCES payments(id),
  conversation_id BIGINT REFERENCES whatsapp_conversations(id),
  provider_media_id VARCHAR(200),
  mime_type VARCHAR(60) NOT NULL,
  content BYTEA NOT NULL,
  read_reference VARCHAR(120),           -- the UPI reference read from the picture (OCR), if any
  read_amount NUMERIC(12, 2),            -- the amount read from the picture, if any
  ocr_text TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT chk_proof_size CHECK (octet_length(content) <= 10485760)
);
CREATE INDEX IF NOT EXISTS ix_payment_proofs_payment ON payment_proofs (payment_id);
CREATE INDEX IF NOT EXISTS ix_payment_proofs_booking ON payment_proofs (booking_id);
GRANT SELECT, INSERT ON payment_proofs TO resort_app_runtime;
GRANT UPDATE (payment_id) ON payment_proofs TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;

INSERT INTO notification_templates (resort_id, event_code, channel, provider_template_name, body, description)
SELECT r.id, v.e, 'WHATSAPP', v.p, v.b, v.d FROM resorts r CROSS JOIN (VALUES
  ('PAYMENT_CHECK', 'payment_check_v1', '{details}',
   'To the resort''s WhatsApp number: has this UPI payment reached the bank account? Buttons Yes / No'),
  ('PAYMENT_NOT_RECEIVED', 'payment_not_received_v1', 'Hello {guest_name},' || chr(10) || '{details}',
   'To the guest: the payment was not found in the bank account')
) AS v(e, p, b, d)
ON CONFLICT (resort_id, event_code, channel, language_code) DO NOTHING;
