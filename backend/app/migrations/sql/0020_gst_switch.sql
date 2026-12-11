-- Change request of 9 Dec 2026: the administrator can switch GST off. Off = no tax rule is applied to new
-- quotes and bookings (stay, extra guests, meals, corporate package, service charges); bookings already made
-- keep the tax they were priced with. The tax rules stay, so GST can be switched on again.
SET search_path TO resort_app, public;

ALTER TABLE resort_configuration ADD COLUMN gst_enabled BOOLEAN NOT NULL DEFAULT TRUE;
