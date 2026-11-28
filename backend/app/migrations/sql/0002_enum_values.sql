-- Extracted verbatim from Resort_Booking_Development_Specification_v2.0.md, sections: B6.12.1 (ALTER TYPE ... ADD VALUE, own step)
SET search_path TO resort_app, public;

ALTER TYPE payment_status ADD VALUE IF NOT EXISTS 'NEEDS_REVIEW';
ALTER TYPE payment_status ADD VALUE IF NOT EXISTS 'DISPUTED';
