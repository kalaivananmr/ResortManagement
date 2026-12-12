SET search_path TO resort_app, public;

-- Change request of 12 Dec 2026: the booking form in WhatsApp, the rules and regulations PDF with the booking
-- confirmation, and the bill (invoice PDF) at check-out. A booking records when its bill went to the guest.
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS bill_sent_at TIMESTAMPTZ;

-- Wording the administrator can edit (Chatbot & messages), for every resort. provider_template_name is the
-- approved WhatsApp template (with a document header) used outside the 24-hour window.
INSERT INTO notification_templates (resort_id, event_code, channel, provider_template_name, body, description)
SELECT r.id, v.e, 'WHATSAPP', v.p, v.b, v.d FROM resorts r CROSS JOIN (VALUES
  ('BOOKING_RULES', 'booking_rules_v1', 'Hello {guest_name},' || chr(10) || '{details}',
   'Rules and regulations (PDF) sent with the booking confirmation'),
  ('STAY_BILL', 'stay_bill_v1', 'Hello {guest_name},' || chr(10) || '{details}',
   'The bill of the stay (invoice PDF) sent at check-out'),
  ('BOT_BOOKING_FORM', NULL,
   'Please tap "Booking form" below: pick your check-in and check-out dates on the calendar, and enter the number '
   || 'of adults, the number of children and their ages. I will reply with the availability and the price.',
   'Chatbot: sends the booking form (dates on a calendar, adults, children and ages)')
) AS v(e, p, b, d)
ON CONFLICT (resort_id, event_code, channel, language_code) DO NOTHING;
