-- Extracted verbatim from Resort_Booking_Development_Specification_v2.0.md, sections: B7
SET search_path TO resort_app, public;

CREATE INDEX idx_bookings_resort_dates
  ON bookings (resort_id, check_in, check_out);

CREATE INDEX idx_bookings_customer_created
  ON bookings (customer_id, created_at DESC);

CREATE INDEX idx_bookings_status
  ON bookings (resort_id, status);

CREATE INDEX idx_allocations_expiry
  ON inventory_allocations (hold_expires_at)
  WHERE status = 'HELD';

CREATE INDEX idx_payments_booking_status
  ON payments (booking_id, status);

CREATE INDEX idx_payment_schedule_due
  ON booking_payment_schedule (due_at, status);

CREATE INDEX idx_enquiries_status_created
  ON enquiries (resort_id, enquiry_status, created_at DESC);

CREATE INDEX idx_whatsapp_enquiry_received
  ON whatsapp_messages (enquiry_id, received_at);

CREATE INDEX idx_audit_entity
  ON audit_logs (resort_id, entity_name, entity_id, created_at DESC);

CREATE INDEX idx_pricing_rules_lookup
  ON pricing_rules (resort_id, is_active, valid_from, valid_to, priority);
