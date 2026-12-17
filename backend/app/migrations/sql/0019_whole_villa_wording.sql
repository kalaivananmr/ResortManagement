-- Change request of 9 Dec 2026: rooms are no longer shown anywhere; the property is called the whole villa.
SET search_path TO resort_app, public;

-- The property type is still the default 'Resort' unless the administrator changed it.
UPDATE resorts SET property_type = 'Villa', updated_at = now() WHERE property_type = 'Resort';

-- The seeded chatbot answer about facilities mentioned three rooms (only if nobody edited it).
UPDATE chatbot_knowledge_articles
   SET approved_answer = 'The villa is booked as a whole, with a swimming pool (open 7:00 AM to 8:00 PM; children under 12 must be supervised), free Wi-Fi, parking and a garden.'
 WHERE approved_answer = 'The resort has three rooms, a swimming pool (open 7:00 AM to 8:00 PM; children under 12 must be supervised), free Wi-Fi, parking and a garden. You can book one room, several rooms or the whole resort.';

-- The seeded booking terms said rooms can be booked separately. Where the terms in force still say so, a new
-- version takes effect now with only that sentence changed; earlier versions stay for bookings that accepted them.
INSERT INTO terms_versions (resort_id, document_type, version_label, content, effective_from)
SELECT t.resort_id, 'TERMS', left(t.version_label || ' whole villa', 30),
       replace(t.content, '1. Rooms can be booked separately, or the whole resort can be booked together. Check-in',
                          '1. The villa is booked as a whole. Check-in'),
       now()
  FROM terms_versions t
 WHERE t.document_type = 'TERMS'
   AND t.effective_from = (SELECT max(x.effective_from) FROM terms_versions x
                            WHERE x.resort_id = t.resort_id AND x.document_type = 'TERMS' AND x.effective_from <= now())
   AND strpos(t.content, '1. Rooms can be booked separately, or the whole resort can be booked together.') > 0;
