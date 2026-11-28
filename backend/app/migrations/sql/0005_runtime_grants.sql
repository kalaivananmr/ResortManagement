-- Phase 1: least-privilege grants for the runtime role (B10, B6.12.6a, B6.12.12)
-- and the permission catalogue (A2.1, B6.12.4).
SET search_path TO resort_app, public;

GRANT USAGE ON SCHEMA resort_app TO resort_app_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA resort_app TO resort_app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA resort_app TO resort_app_runtime;
GRANT SELECT ON public.alembic_version TO resort_app_runtime;   -- health check reports schema version

-- Audit tables are append-only for the runtime role (B6.12.12, A19).
REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM resort_app_runtime;
REVOKE UPDATE, DELETE, TRUNCATE ON booking_status_history FROM resort_app_runtime;
REVOKE UPDATE, DELETE, TRUNCATE ON booking_payment_state_history FROM resort_app_runtime;

-- Price-list history: rows are never edited or deleted, only closed (B6.12.6a).
REVOKE UPDATE, DELETE, TRUNCATE ON pricing_rules, special_dates, guest_charge_rules, food_pricing_rules
  FROM resort_app_runtime;
GRANT UPDATE (superseded_at) ON pricing_rules, special_dates, guest_charge_rules, food_pricing_rules
  TO resort_app_runtime;

-- Terms versions are immutable once created (A5.11: the exact version accepted is kept).
REVOKE UPDATE, DELETE, TRUNCATE ON terms_versions FROM resort_app_runtime;

-- The permission catalogue is reference data managed by migrations only.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON permissions FROM resort_app_runtime;

INSERT INTO permissions (permission_code, description) VALUES
 ('booking.create_first',      'Make the first booking on the web/app (guest)'),
 ('booking.view_own',          'View own bookings (guest)'),
 ('booking.request_change',    'Send change, cancellation or food requests (guest)'),
 ('payment.pay',               'Pay a booking, balance or additional amount (guest)'),
 ('terms.accept',              'Accept terms, house rules and cancellation policy'),
 ('occupancy.check',           'Check guest classification and occupancy limits'),
 ('booking.create_on_behalf',  'Create phone or WhatsApp bookings for a guest'),
 ('booking.view_all',          'View all bookings and enquiries'),
 ('booking.amend',             'Change guests, food or contact on a booking'),
 ('booking.cancel_on_behalf',  'Cancel a booking for a guest'),
 ('booking.resort_cancel',     'Resort-initiated cancellation'),
 ('booking.check_in_out',      'Record check-in, check-out and no-show'),
 ('date_block.manage',         'Block and unblock dates'),
 ('payment_link.manage',       'Send and cancel payment links'),
 ('payment.record_offline',    'Record an offline payment (if D-26 allows)'),
 ('payment.verify_offline',    'Verify an offline payment recorded by another user'),
 ('refund.process',            'Process refunds'),
 ('refund.approve',            'Approve a refund outside policy or waive a charge'),
 ('food.override_deadline',    'Override the food selection deadline'),
 ('enquiry.manage',            'Manage enquiries and WhatsApp handover'),
 ('reports.view',              'View operational and finance reports'),
 ('booking.change_dates',      'Change the dates of a confirmed booking (Administrator only)'),
 ('config.manage',             'Configure resort parameters (Administrator only)'),
 ('terms.manage',              'Create terms, house rules and privacy notice versions (Administrator only)'),
 ('users.manage',              'Manage users and roles (Administrator only)'),
 ('audit.view',                'View the audit log')
ON CONFLICT (permission_code) DO NOTHING;
