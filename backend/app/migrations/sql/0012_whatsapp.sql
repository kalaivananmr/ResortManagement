-- Phase 7: WhatsApp and notifications (A12, B6.12.9, B6.12.10, B8.7) with the decisions of 28 Nov 2026
-- (docs/decisions.md): item 11 Meta WhatsApp Cloud API, number owned by the resort; D-30 the chatbot may not
-- cancel; D-35 English only, staff hours 10 AM - 6 PM (admin settings); D-36 notifications by WhatsApp and
-- email; D-41 guests book on the web only, WhatsApp is for enquiries and staff complete bookings.
SET search_path TO resort_app, public;

-- D-35: staff availability hours decide what the chatbot says at a handover; the chatbot can be switched off.
ALTER TABLE resort_configuration
  ADD COLUMN staff_hours_start TIME NOT NULL DEFAULT '10:00',
  ADD COLUMN staff_hours_end TIME NOT NULL DEFAULT '18:00',
  ADD COLUMN chatbot_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN chatbot_unanswered_limit SMALLINT NOT NULL DEFAULT 2
    CHECK (chatbot_unanswered_limit BETWEEN 1 AND 5),
  ADD CONSTRAINT chk_staff_hours CHECK (staff_hours_end > staff_hours_start);

-- Conversation state: what the chatbot has understood so far, who handles it, when it was handed over.
ALTER TABLE whatsapp_conversations
  ADD COLUMN bot_context JSONB NOT NULL DEFAULT '{}'::jsonb,
  ADD COLUMN assigned_user_id BIGINT REFERENCES users(id),
  ADD COLUMN handover_at TIMESTAMPTZ,
  ADD COLUMN closed_at TIMESTAMPTZ,
  ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD CONSTRAINT chk_handover_reason CHECK (handover_reason IS NULL OR handover_reason IN
    ('HUMAN_REQUESTED', 'UNANSWERED', 'EXCEPTION_REQUEST', 'CANCELLATION_REQUEST', 'INTEGRATION_ERROR',
     'STAFF_TAKEOVER'));
-- One open conversation per WhatsApp number.
CREATE UNIQUE INDEX uq_wa_open_conversation ON whatsapp_conversations (resort_id, wa_contact_e164)
  WHERE state <> 'CLOSED';
CREATE INDEX idx_wa_conversations_state ON whatsapp_conversations (state, updated_at DESC);

ALTER TABLE whatsapp_messages
  ADD COLUMN sender VARCHAR(12) NOT NULL DEFAULT 'CUSTOMER'
    CHECK (sender IN ('CUSTOMER', 'BOT', 'STAFF', 'SYSTEM')),
  ADD COLUMN sent_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN notification_id BIGINT REFERENCES notifications(id),
  ADD COLUMN status_updated_at TIMESTAMPTZ;
CREATE INDEX idx_wa_messages_conversation ON whatsapp_messages (conversation_id, id);

-- A12.3: approved answers, matched by keywords; they may not contain prices (prices come only from the engine).
ALTER TABLE chatbot_knowledge_articles
  ADD COLUMN keywords TEXT NOT NULL DEFAULT '',
  ADD COLUMN sort_order SMALLINT NOT NULL DEFAULT 0,
  ADD CONSTRAINT chk_answer_has_no_price CHECK (approved_answer !~* '(₹|\mrs\.?\s*[0-9]|\minr\M|rupee)'),
  ADD CONSTRAINT uq_knowledge_topic UNIQUE (resort_id, topic, language_code);

ALTER TABLE notification_templates
  ADD COLUMN description VARCHAR(200),
  ADD COLUMN updated_by_user_id BIGINT REFERENCES users(id),
  ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- B8.7: a WhatsApp message skipped for lack of opt-in falls back to email (D-36); the fallback points back.
ALTER TABLE notifications
  ADD COLUMN fallback_of_id BIGINT REFERENCES notifications(id);
CREATE INDEX idx_notifications_provider_msg ON notifications (provider_message_id) WHERE provider_message_id IS NOT NULL;
CREATE INDEX idx_notifications_booking ON notifications (booking_id, event_code);

-- Consent and message history are never rewritten.
REVOKE UPDATE, DELETE, TRUNCATE ON customer_consents FROM resort_app_runtime;
REVOKE DELETE, TRUNCATE ON whatsapp_messages, whatsapp_conversations, notifications FROM resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
