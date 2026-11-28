# Resort Booking Management System
## Technical Design Specification (TDS) – Version 1.0
### Initial Release: Architecture, Database Schema, ERD and Data Integrity

**Document status:** Initial technical baseline for review  
**Source baseline:** Resort Booking Management BRD v1.1  
**Application model:** Single-resort booking; schema designed to support multiple resorts  
**Expected concurrency:** 50 concurrent users  
**Recommended architecture:** Modular monolith

---

## 1. Purpose and Scope

This Technical Design Specification (TDS) translates the approved business requirements into an initial technical design. This release covers:

1. System architecture and technical boundaries.
2. PostgreSQL database design and DDL.
3. Entity relationship diagram (ERD).
4. Database constraints, indexes and transaction rules.
5. Booking inventory concurrency and payment callback safety.

API contracts, detailed pricing algorithms, UI specifications, WhatsApp integration details, infrastructure sizing and test cases will be elaborated in subsequent TDS sections.

## 2. Confirmed Business Baseline

| Parameter | Approved requirement |
|---|---|
| Resort inventory | One complete resort per booking |
| Booking duration | One or multiple nights |
| Check-in | 12:00 PM resort-local time |
| Check-out | 11:00 AM resort-local time |
| Occupancy | Configurable; no hardcoded capacity |
| Initial advance amount | ₹1,000, non-refundable; configurable |
| Balance payment deadline | Configurable |
| Cancellation tiers | Maximum nine per policy |
| Refund percentage | Administrator-configurable |
| Food meals | Breakfast, lunch and dinner |
| Menu options | Maximum nine per meal |
| Food pricing | Configurable |
| Food selection deadline | Configurable |
| Booking hold | 10 minutes |
| Taxes | Configurable |
| Additional guest charges | Configurable |
| Confirmation | Automatic after verified payment |
| Voice enquiries | Staff-created |
| WhatsApp enquiries | Automated initial handling with human handover |
| Concurrency target | 50 concurrent users |

### 2.1 Explicit design assumptions

The following are implementation assumptions, not additional approved business rules:

- The resort is represented as an inventory resource. This prevents overlapping reservations for the same resort.
- Booking date ranges use a half-open interval: check-in date inclusive, check-out date exclusive.
- The resort's configured timezone is used to interpret check-in, check-out, cancellation and payment deadlines.
- A booking stores immutable price and cancellation-policy snapshots at confirmation.
- A payment gateway callback is not trusted until its signature and transaction status are verified server-side.
- The initial schema is multi-resort-ready, but the first deployment may operate one resort.
- Exact GST rates, tax treatment, adult/child age thresholds, refund treatment of taxes and gateway fees, and late-payment rules remain business decisions.

## 3. Recommended System Architecture

### 3.1 Architecture style

Use a **modular monolith** for the first release. Deploy one backend application with clearly separated business modules. This is appropriate for the current single-resort scope and 50-user concurrency target and avoids unnecessary distributed-system complexity.

### 3.2 Logical architecture

```text
Customer Web / Mobile App       Staff / Admin Web App
             |                           |
             +-------------+-------------+
                           |
                       HTTPS API
                           |
                 Reverse Proxy / WAF
                           |
                  FastAPI Application
       +-------------------+--------------------+
       |                   |                    |
  Booking Module      Pricing Module       Customer Module
       |                   |                    |
  Payment Module      Food Module          Enquiry Module
       |                   |                    |
  Cancellation         Notification         Admin / RBAC
       +-------------------+--------------------+
                           |
              PostgreSQL  +  Redis
                           |
                  Background Workers
                           |
      Payment Gateway / WhatsApp / SMS / Email
```

### 3.3 Technology baseline

| Layer | Proposed technology |
|---|---|
| Web frontend | React + TypeScript |
| Mobile | React Native |
| Backend | Python FastAPI |
| Database | PostgreSQL |
| ORM and migrations | SQLAlchemy + Alembic |
| Cache / short-lived coordination | Redis |
| Background processing | Celery or equivalent worker |
| Authentication | Keycloak or equivalent OIDC provider |
| API documentation | OpenAPI |
| Containerization | Docker |
| CI/CD | GitHub Actions |
| Error tracking | Sentry |
| Metrics and dashboards | Prometheus + Grafana |

The database remains the source of truth for inventory, booking status and payment records. Redis must not be the sole authority for confirming availability.

## 4. Database Design Principles

1. Use PostgreSQL as the system of record.
2. Use `NUMERIC(12,2)` for money; never use floating-point columns for financial amounts.
3. Store timestamps as `TIMESTAMPTZ` in UTC. Store the resort timezone as an IANA timezone identifier, such as `Asia/Kolkata`.
4. Store stay dates as `DATE`; check-in and check-out clock times are resort configuration.
5. Use foreign keys for referential integrity.
6. Use database constraints to protect inventory from overlapping active allocations.
7. Use idempotency keys for booking creation and payment processing.
8. Preserve confirmed booking prices, taxes, food charges and policy terms as snapshots.
9. Keep audit history for administrative configuration changes.
10. Use soft deactivation for master/configuration records where historical bookings may reference them.

## 5. Entity Relationship Diagram

The following Mermaid ERD describes the principal entities and relationships. It can be rendered in Mermaid-compatible Markdown viewers.

```mermaid
erDiagram
    RESORT ||--o{ RESORT_CONFIGURATION : has
    RESORT ||--o{ CUSTOMERS : serves
    RESORT ||--o{ BOOKINGS : receives
    RESORT ||--o{ PRICING_RULES : defines
    RESORT ||--o{ FOOD_MEALS : offers
    RESORT ||--o{ CANCELLATION_POLICIES : defines
    RESORT ||--o{ INVENTORY_ALLOCATIONS : allocates

    CUSTOMERS ||--o{ BOOKINGS : makes
    CUSTOMERS ||--o{ ENQUIRIES : raises
    BOOKINGS ||--|| INVENTORY_ALLOCATIONS : reserves
    BOOKINGS ||--o{ BOOKING_GUESTS : includes
    BOOKINGS ||--o{ BOOKING_STATUS_HISTORY : tracks
    BOOKINGS ||--o{ BOOKING_PRICE_LINES : snapshots
    BOOKINGS ||--o{ PAYMENTS : receives
    PAYMENTS ||--o{ REFUNDS : may_have
    BOOKINGS ||--o{ BOOKING_FOOD_SELECTIONS : selects
    FOOD_MEALS ||--o{ FOOD_MENU_OPTIONS : contains
    FOOD_MENU_OPTIONS ||--o{ BOOKING_FOOD_SELECTIONS : selected_as
    BOOKINGS ||--o{ BOOKING_PAYMENT_SCHEDULE : schedules
    CANCELLATION_POLICIES ||--|{ CANCELLATION_POLICY_TIERS : contains
    BOOKINGS }o--|| CANCELLATION_POLICIES : snapshots_policy
    RESORT ||--o{ TAX_RULES : configures
    RESORT ||--o{ GUEST_CHARGE_RULES : configures
    RESORT ||--o{ USERS : employs
    USERS ||--o{ AUDIT_LOGS : creates
    ENQUIRIES ||--o{ WHATSAPP_MESSAGES : contains
    ENQUIRIES ||--o{ ENQUIRY_ASSIGNMENTS : assigned
    ENQUIRIES o|--o| BOOKINGS : converts_to
```

## 6. PostgreSQL Database Schema (DDL)

### 6.1 Deployment notes

- PostgreSQL 15 or later is recommended.
- Run DDL through version-controlled Alembic migrations.
- Execute the migration using a dedicated database migration role.
- The application runtime role should not own tables or have permission to disable constraints.
- The DDL below is a baseline and must be validated in a development database before production migration.

### 6.2 Extensions and common types

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS resort_app;
SET search_path TO resort_app, public;

CREATE TYPE booking_status AS ENUM (
  'PENDING_PAYMENT', 'CONFIRMED', 'CHECKED_IN',
  'CHECKED_OUT', 'CANCELLED', 'NO_SHOW', 'EXPIRED'
);

CREATE TYPE allocation_status AS ENUM ('HELD', 'CONFIRMED', 'RELEASED', 'EXPIRED');

CREATE TYPE payment_status AS ENUM (
  'INITIATED', 'PENDING', 'SUCCESS', 'FAILED', 'PARTIALLY_REFUNDED', 'REFUNDED'
);

CREATE TYPE payment_kind AS ENUM ('ADVANCE', 'BALANCE', 'FULL', 'ADDITIONAL');

CREATE TYPE enquiry_channel AS ENUM ('VOICE', 'WHATSAPP', 'WEB', 'MOBILE', 'WALK_IN');

CREATE TYPE meal_type AS ENUM ('BREAKFAST', 'LUNCH', 'DINNER');
```

### 6.3 Resort and configuration

```sql
CREATE TABLE resorts (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name VARCHAR(160) NOT NULL,
  code VARCHAR(40) NOT NULL UNIQUE,
  timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata',
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE resort_configuration (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  effective_from DATE NOT NULL,
  effective_to DATE,
  check_in_time TIME NOT NULL DEFAULT TIME '12:00',
  check_out_time TIME NOT NULL DEFAULT TIME '11:00',
  max_total_guests INTEGER NOT NULL CHECK (max_total_guests > 0),
  max_adults INTEGER CHECK (max_adults IS NULL OR max_adults >= 0),
  max_children INTEGER CHECK (max_children IS NULL OR max_children >= 0),
  advance_amount NUMERIC(12,2) NOT NULL DEFAULT 1000 CHECK (advance_amount >= 0),
  hold_duration_minutes INTEGER NOT NULL DEFAULT 10 CHECK (hold_duration_minutes > 0),
  food_selection_cutoff_hours INTEGER NOT NULL DEFAULT 24 CHECK (food_selection_cutoff_hours >= 0),
  balance_due_before_checkin_hours INTEGER,
  currency CHAR(3) NOT NULL DEFAULT 'INR',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (effective_to IS NULL OR effective_to >= effective_from),
  UNIQUE (resort_id, effective_from)
);
```

**Design note:** The `max_total_guests` value is mandatory configuration, not an application default. The resort must be configured before bookings can be accepted. Effective-dated configuration overlap should be prevented through a further exclusion constraint or controlled configuration service in the production migration.

### 6.4 Customers and users

```sql
CREATE TABLE customers (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  full_name VARCHAR(160) NOT NULL,
  mobile_e164 VARCHAR(20) NOT NULL,
  email VARCHAR(254),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (resort_id, mobile_e164)
);

CREATE TABLE users (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  identity_provider_subject VARCHAR(200) NOT NULL,
  display_name VARCHAR(160) NOT NULL,
  email VARCHAR(254),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (resort_id, identity_provider_subject)
);

CREATE TABLE roles (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  role_code VARCHAR(50) NOT NULL,
  role_name VARCHAR(100) NOT NULL,
  UNIQUE (resort_id, role_code)
);

CREATE TABLE user_roles (
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role_id BIGINT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, role_id)
);
```

Authentication credentials should be managed by the selected identity provider. Do not store plaintext passwords in the application database.

### 6.5 Enquiries and booking inventory

```sql
CREATE TABLE enquiries (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  customer_id BIGINT REFERENCES customers(id),
  channel enquiry_channel NOT NULL,
  requested_check_in DATE,
  requested_check_out DATE,
  guest_count INTEGER CHECK (guest_count IS NULL OR guest_count > 0),
  enquiry_status VARCHAR(30) NOT NULL DEFAULT 'OPEN',
  enquiry_notes TEXT,
  assigned_user_id BIGINT REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (
    requested_check_out IS NULL OR requested_check_in IS NULL
    OR requested_check_out > requested_check_in
  )
);

CREATE TABLE inventory_allocations (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  stay_dates DATERANGE NOT NULL,
  status allocation_status NOT NULL,
  hold_expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (NOT isempty(stay_dates)),
  CHECK (lower_inc(stay_dates) AND NOT upper_inc(stay_dates)),
  CHECK (
    (status = 'HELD' AND hold_expires_at IS NOT NULL)
    OR status <> 'HELD'
  ),
  EXCLUDE USING GIST (
    resort_id WITH =,
    stay_dates WITH &&
  ) WHERE (status IN ('HELD', 'CONFIRMED'))
);

CREATE TABLE bookings (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  customer_id BIGINT NOT NULL REFERENCES customers(id),
  enquiry_id BIGINT REFERENCES enquiries(id),
  inventory_allocation_id BIGINT NOT NULL UNIQUE REFERENCES inventory_allocations(id),
  booking_reference VARCHAR(30) NOT NULL UNIQUE,
  check_in DATE NOT NULL,
  check_out DATE NOT NULL,
  guest_count INTEGER NOT NULL CHECK (guest_count > 0),
  adult_count INTEGER NOT NULL CHECK (adult_count >= 0),
  child_count INTEGER NOT NULL CHECK (child_count >= 0),
  status booking_status NOT NULL DEFAULT 'PENDING_PAYMENT',
  booking_channel enquiry_channel NOT NULL,
  cancellation_policy_snapshot JSONB,
  currency CHAR(3) NOT NULL DEFAULT 'INR',
  confirmed_at TIMESTAMPTZ,
  cancelled_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (check_out > check_in),
  CHECK (guest_count = adult_count + child_count)
);

CREATE TABLE booking_guests (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  guest_name VARCHAR(160),
  guest_type VARCHAR(20) NOT NULL CHECK (guest_type IN ('ADULT', 'CHILD')),
  age_years INTEGER CHECK (age_years IS NULL OR age_years >= 0)
);

CREATE TABLE booking_status_history (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  old_status booking_status,
  new_status booking_status NOT NULL,
  changed_by_user_id BIGINT REFERENCES users(id),
  change_reason TEXT,
  changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

**Inventory integrity rule:** Both active holds and confirmed allocations occupy inventory. The exclusion constraint prevents overlapping active allocations for the same resort. An expired hold must be changed to `EXPIRED` or `RELEASED` before it stops blocking inventory. Do not rely on `NOW()` in a partial-index predicate; PostgreSQL requires index predicates to be immutable.

### 6.6 Pricing and booking price snapshots

```sql
CREATE TABLE pricing_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  rule_name VARCHAR(120) NOT NULL,
  rule_type VARCHAR(30) NOT NULL,
  priority INTEGER NOT NULL,
  valid_from DATE NOT NULL,
  valid_to DATE,
  day_of_week SMALLINT CHECK (day_of_week BETWEEN 0 AND 6),
  nightly_rate NUMERIC(12,2) NOT NULL CHECK (nightly_rate >= 0),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE booking_price_lines (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  service_date DATE NOT NULL,
  line_type VARCHAR(30) NOT NULL,
  description VARCHAR(200) NOT NULL,
  quantity NUMERIC(10,2) NOT NULL DEFAULT 1 CHECK (quantity >= 0),
  unit_amount NUMERIC(12,2) NOT NULL CHECK (unit_amount >= 0),
  tax_amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (tax_amount >= 0),
  line_total NUMERIC(12,2) NOT NULL CHECK (line_total >= 0),
  source_rule_id BIGINT REFERENCES pricing_rules(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

A confirmed booking's price lines are a historical snapshot. Changes to pricing rules must not update existing booking price lines.

### 6.7 Cancellation policies

```sql
CREATE TABLE cancellation_policies (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  policy_name VARCHAR(120) NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  effective_from DATE NOT NULL,
  effective_to DATE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

CREATE TABLE cancellation_policy_tiers (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  policy_id BIGINT NOT NULL REFERENCES cancellation_policies(id) ON DELETE CASCADE,
  tier_number SMALLINT NOT NULL CHECK (tier_number BETWEEN 1 AND 9),
  min_hours_before_checkin NUMERIC(8,2) NOT NULL CHECK (min_hours_before_checkin >= 0),
  max_hours_before_checkin NUMERIC(8,2),
  refund_percentage NUMERIC(5,2) NOT NULL CHECK (refund_percentage BETWEEN 0 AND 100),
  applies_to VARCHAR(20) NOT NULL CHECK (applies_to IN ('ADVANCE', 'FULL_PAYMENT', 'BOTH')),
  UNIQUE (policy_id, tier_number),
  CHECK (
    max_hours_before_checkin IS NULL
    OR max_hours_before_checkin > min_hours_before_checkin
  )
);
```

The maximum of nine tiers is enforced by `tier_number` and uniqueness. A service-level validation or database trigger must additionally reject overlapping or incomplete threshold ranges. The ₹1,000 advance must be excluded from refundable amounts irrespective of tier.

### 6.8 Food menus and booking selections

```sql
CREATE TABLE food_meals (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  meal_type meal_type NOT NULL,
  display_name VARCHAR(80) NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (resort_id, meal_type)
);

CREATE TABLE food_menu_options (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  meal_id BIGINT NOT NULL REFERENCES food_meals(id) ON DELETE CASCADE,
  option_number SMALLINT NOT NULL CHECK (option_number BETWEEN 1 AND 9),
  option_name VARCHAR(120) NOT NULL,
  description TEXT,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (meal_id, option_number),
  UNIQUE (meal_id, option_name)
);

CREATE TABLE food_pricing_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  menu_option_id BIGINT NOT NULL REFERENCES food_menu_options(id),
  pricing_type VARCHAR(20) NOT NULL CHECK (pricing_type IN ('COMPLIMENTARY', 'PER_PERSON', 'FIXED_PACKAGE')),
  amount NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (amount >= 0),
  valid_from DATE NOT NULL,
  valid_to DATE,
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE booking_food_selections (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  service_date DATE NOT NULL,
  meal_id BIGINT NOT NULL REFERENCES food_meals(id),
  menu_option_id BIGINT NOT NULL REFERENCES food_menu_options(id),
  guest_quantity INTEGER NOT NULL CHECK (guest_quantity >= 0),
  special_instructions TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (booking_id, service_date, meal_id)
);
```

The maximum nine options per meal is enforced by `option_number` values 1–9. The application must also validate that a selected menu option belongs to the meal and is active for the requested service date.

### 6.9 Taxes and additional guest charges

```sql
CREATE TABLE tax_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  tax_name VARCHAR(80) NOT NULL,
  tax_rate NUMERIC(7,4) NOT NULL CHECK (tax_rate BETWEEN 0 AND 100),
  calculation_mode VARCHAR(12) NOT NULL CHECK (calculation_mode IN ('INCLUSIVE', 'EXCLUSIVE')),
  applies_to VARCHAR(30) NOT NULL,
  valid_from DATE NOT NULL,
  valid_to DATE,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE guest_charge_rules (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  rule_name VARCHAR(120) NOT NULL,
  guest_type VARCHAR(20) NOT NULL CHECK (guest_type IN ('ADULT', 'CHILD', 'ANY')),
  included_guest_count INTEGER NOT NULL DEFAULT 0 CHECK (included_guest_count >= 0),
  charge_per_guest NUMERIC(12,2) NOT NULL CHECK (charge_per_guest >= 0),
  valid_from DATE NOT NULL,
  valid_to DATE,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (valid_to IS NULL OR valid_to >= valid_from)
);
```

### 6.10 Payments, refunds and payment schedule

```sql
CREATE TABLE payments (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id),
  payment_kind payment_kind NOT NULL,
  provider VARCHAR(40) NOT NULL,
  provider_order_id VARCHAR(120),
  provider_payment_id VARCHAR(120),
  idempotency_key VARCHAR(120) NOT NULL UNIQUE,
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  currency CHAR(3) NOT NULL DEFAULT 'INR',
  status payment_status NOT NULL DEFAULT 'INITIATED',
  verified_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (provider, provider_payment_id)
);

CREATE TABLE refunds (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  payment_id BIGINT NOT NULL REFERENCES payments(id),
  provider_refund_id VARCHAR(120),
  idempotency_key VARCHAR(120) NOT NULL UNIQUE,
  amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  status VARCHAR(20) NOT NULL CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED')),
  reason TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (provider_refund_id)
);

CREATE TABLE booking_payment_schedule (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  booking_id BIGINT NOT NULL REFERENCES bookings(id) ON DELETE CASCADE,
  payment_component VARCHAR(20) NOT NULL CHECK (payment_component IN ('ADVANCE', 'BALANCE')),
  due_at TIMESTAMPTZ NOT NULL,
  amount_due NUMERIC(12,2) NOT NULL CHECK (amount_due >= 0),
  amount_paid NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (amount_paid >= 0),
  status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
    CHECK (status IN ('PENDING', 'PARTIALLY_PAID', 'PAID', 'OVERDUE', 'WAIVED')),
  CHECK (amount_paid <= amount_due),
  UNIQUE (booking_id, payment_component)
);
```

### 6.11 WhatsApp, assignments and audit

```sql
CREATE TABLE whatsapp_messages (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  enquiry_id BIGINT NOT NULL REFERENCES enquiries(id) ON DELETE CASCADE,
  provider_message_id VARCHAR(160) UNIQUE,
  direction VARCHAR(10) NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND')),
  message_type VARCHAR(30) NOT NULL,
  message_text TEXT,
  delivery_status VARCHAR(20),
  received_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE enquiry_assignments (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  enquiry_id BIGINT NOT NULL REFERENCES enquiries(id) ON DELETE CASCADE,
  assigned_user_id BIGINT NOT NULL REFERENCES users(id),
  assigned_by_user_id BIGINT REFERENCES users(id),
  assignment_reason TEXT,
  assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  released_at TIMESTAMPTZ
);

CREATE TABLE audit_logs (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  resort_id BIGINT NOT NULL REFERENCES resorts(id),
  actor_user_id BIGINT REFERENCES users(id),
  entity_name VARCHAR(100) NOT NULL,
  entity_id VARCHAR(100) NOT NULL,
  action VARCHAR(30) NOT NULL,
  before_data JSONB,
  after_data JSONB,
  correlation_id VARCHAR(100),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

## 7. Required Indexes

```sql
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
```

The GiST exclusion constraint on `inventory_allocations` creates its own supporting index. Avoid adding redundant indexes without query-plan evidence.

## 8. Booking and Inventory Transaction Design

### 8.1 Create a hold

The hold creation operation must be transactional:

1. Validate dates: `check_out > check_in`.
2. Load the effective resort configuration.
3. Validate guest count against configured occupancy.
4. Calculate the requested stay range as `[check_in, check_out)`.
5. Insert an `inventory_allocations` row with status `HELD` and expiry at current time plus 10 minutes.
6. The exclusion constraint rejects an overlapping active hold or confirmed allocation.
7. Create the pending booking and link it to the allocation.
8. Create the payment order and payment record using an idempotency key.
9. Commit the transaction.

If the allocation insert violates the exclusion constraint, return an unavailable response (HTTP 409).

### 8.2 Expire holds

A scheduled worker should find expired held allocations and update them:

```sql
UPDATE inventory_allocations
SET status = 'EXPIRED', updated_at = NOW()
WHERE status = 'HELD'
  AND hold_expires_at <= NOW();
```

This operation must run frequently (for example, every 30–60 seconds). The hold expiry timestamp is authoritative; the worker provides timely cleanup. Before a new allocation attempt, the application may also expire stale holds for the relevant resort/date range within a transaction.

### 8.3 Confirm payment and booking

On payment callback:

1. Verify provider signature.
2. Fetch/verify payment status with the provider where required.
3. Start a database transaction.
4. Lock the payment and booking rows using `SELECT ... FOR UPDATE`.
5. Check idempotency and whether the payment has already been processed.
6. Confirm that the allocation is still `HELD` and has not expired.
7. If valid, mark payment successful, allocation `CONFIRMED`, booking `CONFIRMED`, and set `confirmed_at`.
8. Record status history and commit.
9. Send confirmation asynchronously after commit.

**Late success rule:** If the provider reports success after the hold expired, do not silently confirm the booking. Mark the payment for reconciliation and follow a defined refund/manual-review process. The business must approve the exact customer-facing handling.

### 8.4 Cancellation

Cancellation must run in a transaction:

1. Lock the booking.
2. Validate that the booking can be cancelled.
3. Calculate hours remaining until the configured check-in timestamp in the resort timezone.
4. Select exactly one matching policy tier.
5. Calculate the refundable eligible amount, excluding the non-refundable advance.
6. Create refund records with idempotency keys.
7. Update booking status to `CANCELLED`.
8. Release the inventory allocation.
9. Record status history and audit details.
10. Initiate refund processing asynchronously.

Do not mark a refund as successful until the payment provider confirms it.

## 9. Data Integrity and Validation Rules

| Area | Rule |
|---|---|
| Dates | Check-out must be later than check-in |
| Stay range | Half-open `[check_in, check_out)` |
| Inventory | No overlapping active holds or confirmed allocations for one resort |
| Occupancy | Guest count cannot exceed effective configured capacity |
| Guest breakdown | Total guests equals adults plus children |
| Hold | Active hold expires after 10 minutes |
| Cancellation tiers | Maximum nine; tier ranges must not overlap |
| Refund percentage | 0–100 |
| Advance | Initial ₹1,000 is non-refundable |
| Food options | Maximum nine options per meal |
| Food selection | One selected option per meal per booking date |
| Food deadline | Changes blocked after configured cutoff unless authorized override is recorded |
| Payment | Amount must be positive; callbacks idempotent |
| Refund | Refund amount cannot exceed refundable captured amount |
| Pricing | Confirmed booking price is immutable snapshot |
| Taxes | Applied tax rule and amount are snapshotted |
| Audit | Configuration and financial changes are attributable |

Some cross-table validations (for example, menu option belongs to selected meal, and refund total does not exceed refundable payment total) require service-layer transactions or database triggers. They are not fully enforceable using simple `CHECK` constraints.

## 10. Security and Database Access

- Use separate database roles for migrations, application runtime and read-only reporting.
- The runtime role must not own tables and must not have permission to bypass constraints.
- Use parameterized SQL and ORM-bound parameters.
- Do not store card data, CVV or payment credentials.
- Keep identity-provider secrets and payment credentials in a secrets manager.
- Apply least-privilege access to customer, payment and audit data.
- If PostgreSQL Row-Level Security is enabled, set tenant/resort context from authenticated server-side identity within each transaction. Never trust a client-supplied `resort_id` or customer ID as authorization.
- Ensure connection-pool reset prevents tenant/session context leaking between requests.

## 11. Operational and Performance Considerations

For 50 concurrent users:

- Start with one or two FastAPI instances behind a reverse proxy/load balancer.
- Use a PostgreSQL managed instance or appropriately backed-up PostgreSQL deployment.
- Use Redis for cache, rate limiting and job coordination, not as the final inventory authority.
- Run background workers separately from API processes.
- Use connection pooling and monitor pool saturation.
- Load-test simultaneous attempts for identical dates, payment callbacks and hold expiry.
- Define performance acceptance thresholds during non-functional testing; the BRD target of 50 concurrent users is a capacity requirement, not proof of performance.

## 12. Required Test Scenarios

| ID | Scenario | Expected result |
|---|---|---|
| DB-001 | Create valid one-night booking hold | Hold and pending booking created |
| DB-002 | Create multi-night booking hold | Correct half-open date range stored |
| DB-003 | Two users hold same dates concurrently | Only one active allocation succeeds |
| DB-004 | Adjacent stays (checkout equals next check-in) | Both allocations allowed |
| DB-005 | Expired hold cleanup | Allocation becomes EXPIRED |
| DB-006 | Payment callback delivered twice | One payment/confirmation outcome |
| DB-007 | Payment succeeds after hold expiry | No silent confirmation; reconciliation path |
| DB-008 | Guest count exceeds configured capacity | Request rejected |
| DB-009 | Configure tenth cancellation tier | Rejected |
| DB-010 | Configure tenth menu option for a meal | Rejected |
| DB-011 | Refund includes non-refundable advance | Advance excluded from refund |
| DB-012 | Pricing rule changes after confirmation | Existing booking snapshot unchanged |
| DB-013 | Invalid checkout date | Request rejected |
| DB-014 | Concurrent cancellation and check-in | One valid state transition only |
| DB-015 | Customer attempts another customer's booking | Access denied |

## 13. Decisions Still Required Before Production

The following BRD items remain open and must be resolved by the business:

1. Adult and child age definitions.
2. Standard occupancy and included guest count for base price.
3. Balance payment default deadline and overdue consequences.
4. Exact cancellation tier boundaries and boundary-time interpretation.
5. Treatment of taxes, food charges, add-ons and gateway fees on cancellation.
6. Food price model and whether each menu option has a distinct price.
7. Food selection deadline default and override approval.
8. Applicable tax rates and inclusive/exclusive treatment, validated by the business/accountant.
9. Additional guest charge thresholds and adult/child rates.
10. Payment gateway selection.
11. WhatsApp Business Platform provider/number setup.
12. Handling of payment success received after a hold expires and inventory has been reallocated.

## 14. Next TDS Deliverables

After review and approval of this database baseline, the next technical design increment should provide:

1. Complete API contracts for every module (OpenAPI-ready).
2. Detailed booking, availability and concurrency algorithms.
3. Dynamic pricing calculation and rule precedence.
4. Advance/full/balance payment state machine.
5. Cancellation and refund calculation specification.
6. Food selection and pricing workflows.
7. WhatsApp webhook and human handover specification.
8. Screen-by-screen web, mobile and admin UI specification.
9. Docker deployment, CI/CD, monitoring and recovery design.
10. Functional, integration, security and 50-concurrent-user load test plan.

---

**Review note:** This is an initial technical baseline derived from BRD v1.1. The DDL is intended for engineering review and migration testing; it must not be applied directly to production without implementation validation, migration review and approval of the open business decisions.
