-- Change request of 9 Dec 2026: the room-wise split is removed; the villa is let only as a whole.
-- The column stays (older configuration versions keep their history); the application refuses to switch it on.
UPDATE resort_app.resort_configuration SET rooms_bookable_separately = FALSE WHERE rooms_bookable_separately;
