-- Phase 3: decision on open item 3 (28 Nov 2026): a balance not paid by its deadline is a
-- "pending bill". Enum values must be committed before use (own step, like 0002).
SET search_path TO resort_app, public;

ALTER TYPE booking_payment_state ADD VALUE IF NOT EXISTS 'PENDING_BILL';
