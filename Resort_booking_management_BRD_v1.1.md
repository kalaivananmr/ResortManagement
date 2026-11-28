# Resort Booking Management System

## Business Requirements Document (BRD) -- Version 1.1

**Document Type:** Business Requirements Baseline\
**Version:** 1.1\
**Status:** Confirmed Business Requirements\
**Platform:** Web Application and Mobile Application\
**Business Domain:** Hospitality / Resort Booking

------------------------------------------------------------------------

## 1. Purpose

This document establishes the confirmed business requirements for a
resort booking management application. The application will manage
bookings, availability, pricing, payments, cancellations, food
preferences, customer enquiries and operational activities.

Bookings may originate through: - Voice calls handled by resort staff. -
WhatsApp enquiries handled by an automated assistant with human
handover. - Website and mobile application. - Bookings created directly
by authorized staff.

All channels must use the same central booking, availability, pricing
and payment rules.

## 2. Resort and Inventory Model

The resort is treated as one complete inventory unit. A customer books
the entire resort rather than individual rooms.

  Parameter                Requirement
  ------------------------ --------------------------------------------------
  Resort configuration     Three-bedroom resort
  Booking inventory        Entire resort
  Inventory rule           Only one overlapping confirmed booking at a time
  Maximum occupancy        Administrator-configurable; no hardcoded default
  Booking duration         One or multiple nights
  Check-in time            12:00 PM
  Check-out time           11:00 AM
  Temporary booking hold   10 minutes

The administrator must be able to configure maximum total occupancy and,
where required, separate adult and child limits.

## 3. Confirmed Business Requirements

  ------------------------------------------------------------------------------------
                    No. Business         Confirmed Requirement        Expected System
                        Parameter                                     Behaviour
  --------------------- ---------------- ---------------------------- ----------------
                      1 Booking duration One or multiple nights       Support
                                                                      multi-day
                                                                      bookings

                      2 Resort inventory One complete resort booking  Prevent
                                         at a time                    overlapping
                                                                      reservations

                      3 Maximum          Configurable                 Administrator
                        occupancy                                     can change
                                                                      maximum guest
                                                                      capacity

                      4 Advance payment  ₹1,000 non-refundable        Advance amount
                                                                      is configurable,
                                                                      with ₹1,000 as
                                                                      the initial
                                                                      business value

                      5 Balance payment  Configurable deadline        Administrator
                                                                      defines when
                                                                      outstanding
                                                                      payment is due

                      6 Cancellation     Maximum nine                 Administrator
                        tiers                                         can configure up
                                                                      to nine tiers

                      7 Refund           Administrator-configurable   Each
                        percentage                                    cancellation
                                                                      tier has its own
                                                                      refund
                                                                      percentage

                      8 Food pricing     Administrator-configurable   Support
                                                                      complimentary,
                                                                      package-based or
                                                                      per-person
                                                                      pricing

                      9 Food selection   Configurable                 Administrator
                        deadline                                      defines the
                                                                      deadline before
                                                                      check-in

                     10 Temporary        10 minutes                   Automatically
                        booking hold                                  release expired
                                                                      holds

                     11 Taxes            Configurable                 Support
                                                                      configurable
                                                                      GST/tax
                                                                      treatment

                     12 Additional guest Configurable                 Apply charges
                        charges                                       based on
                                                                      configured guest
                                                                      rules

                     13 Booking approval Automatic after payment      Confirm booking
                                                                      after successful
                                                                      payment is
                                                                      verified

                     14 Voice booking    Staff-created booking        Staff records
                                                                      the enquiry and
                                                                      creates the
                                                                      booking

                     15 WhatsApp booking Automated enquiry with human Chatbot handles
                                         handover                     initial
                                                                      enquiries and
                                                                      transfers
                                                                      unresolved or
                                                                      complex
                                                                      enquiries to
                                                                      staff

                     16 Food menu        Configurable, maximum nine   Administrator
                                         options per meal             can configure up
                                                                      to nine options
                                                                      for each meal
  ------------------------------------------------------------------------------------

## 4. Occupancy Management

Occupancy limits must be database-driven and configurable through the
administrator portal.

Configuration should support: - Maximum total guests. - Maximum
adults. - Maximum children. - Minimum occupancy, if applicable. -
Standard occupancy, if used for pricing. - Additional guest capacity. -
Additional guest charges.

The system must validate the guest count before creating a booking hold
and again before confirming the booking.

No occupancy value should be hardcoded in application logic.

## 5. Booking and Inventory Management

### 5.1 Booking duration

The application must support one-night and multiple-night stays.

The stay is calculated using calendar dates: - Check-in: 12:00 PM. -
Check-out: 11:00 AM. - A booking from 10 December to 11 December
represents one night.

The pricing engine must calculate the number of billable nights from the
check-in and check-out dates, not by dividing elapsed hours by 24.

### 5.2 Inventory protection

The resort is a single inventory unit. The system must prevent two
overlapping confirmed bookings.

Availability displayed to a customer is informational until the booking
is secured. The backend must revalidate availability during booking-hold
creation and confirmation.

### 5.3 Temporary booking hold

-   Hold duration: 10 minutes.
-   Holds must have an expiry timestamp.
-   Expired holds must be released automatically.
-   An active hold must prevent another customer from securing
    overlapping dates.
-   Payment processing and delayed payment callbacks must be handled
    safely.
-   Hold expiry and payment success races must be resolved
    transactionally.

### 5.4 Booking confirmation

A booking is automatically confirmed only after the backend verifies
successful payment through a trusted payment-gateway response or
verified webhook.

A browser redirect or client-side success message alone must not confirm
a booking.

## 6. Payment Management

The application must support two booking payment options.

### 6.1 Advance payment

-   Initial advance amount: ₹1,000.
-   Advance is non-refundable.
-   The advance amount must be configurable by an authorized
    administrator.
-   The remaining balance is tracked as outstanding.
-   The balance due date is determined by the configured payment
    deadline.

### 6.2 Full payment

-   Customer pays the complete booking amount at the time of booking.
-   Booking confirmation follows successful server-side payment
    verification.
-   Cancellation and refund eligibility follow the applicable
    cancellation policy.

### 6.3 Balance payment deadline

The administrator must be able to configure the balance payment
deadline, including options such as: - Immediately. - A specified number
of hours before check-in. - A specified number of days before
check-in. - Another supported custom deadline.

The system should generate payment reminders before the due date and
flag overdue balances.

### 6.4 Payment records

The system must retain: - Booking reference. - Payment amount and
currency. - Payment method and gateway reference. - Payment status. -
Transaction timestamps. - Idempotency/reference key. - Refund linkage,
where applicable.

Duplicate payment callbacks must not create duplicate payment records or
confirm a booking more than once.

## 7. Cancellation and Refund Management

### 7.1 Configurable cancellation tiers

The administrator can configure between one and nine cancellation tiers.

Each tier should contain: - Cancellation time threshold or range. -
Refund percentage (0--100%). - Applicable booking/payment type. - Policy
effective-from date. - Policy effective-to date, if applicable. -
Active/inactive status. - Display order or priority, where required.

The system must validate that configured time ranges do not overlap and
that the policy covers all intended cancellation windows without
unintended gaps.

### 7.2 Refund calculation

For eligible refundable payments:

`Refund Amount = Eligible Payment Amount × Refund Percentage / 100`

The eligible payment amount and treatment of gateway fees, taxes, food
charges and other add-ons must follow separately approved business
rules.

### 7.3 Non-refundable advance

The ₹1,000 advance payment is non-refundable, regardless of the
cancellation tier.

If additional payments have been collected, the system must apply the
configured policy to the eligible amount without refunding the
non-refundable advance.

### 7.4 Policy snapshot

The cancellation policy applicable at booking confirmation must be
retained with the booking. Subsequent changes to the policy must not
silently alter the terms of an existing confirmed booking.

## 8. Food and Menu Management

The resort offers three meal periods: 1. Breakfast. 2. Lunch. 3. Dinner.

The administrator can configure a maximum of nine menu options for each
meal.

### 8.1 Sample menu options

The following are examples only; administrators can change them.

  Meal        Example Options
  ----------- ------------------------------------------------------
  Breakfast   South Indian, North Indian, Continental
  Lunch       South Indian Meals, North Indian Meals, Variety Rice
  Dinner      South Indian, North Indian, Special Dinner

### 8.2 Food pricing

Food pricing must support: - Complimentary/included in resort package. -
Per-person pricing. - Fixed package pricing.

Pricing rules must be configurable by the administrator.

### 8.3 Food preferences

For each booking, the system must capture: - Booking date. - Meal
period. - Selected menu option. - Number of persons, if applicable. -
Special dietary instructions.

Food selections must be maintained separately for each date of a
multi-night booking.

### 8.4 Food selection deadline

The administrator must configure the deadline by which customers must
finalize food selections. For example, the deadline may be 24 hours
before check-in.

The application must validate changes against the configured deadline
and show the applicable deadline to the customer.

## 9. Dynamic Pricing and Additional Guest Charges

The booking price must be configurable and support demand- and
calendar-based pricing, including: - Weekdays. - Weekends. - Long
weekends. - Festivals. - Summer season. - Peak season or high-demand
dates. - Special date overrides.

Where multiple rules apply, the system must use a defined priority
order. The administrator must be able to manage the rules without a
software release.

Additional guest charges must also be configurable. The system must
calculate them using the approved occupancy and pricing rules.

Once a booking is confirmed, the applied daily rates, discounts,
additional guest charges, taxes and total price must be retained as a
booking price snapshot. Later changes to pricing configuration must not
change an existing confirmed booking.

## 10. Tax Configuration

The application must support administrator-configurable tax treatment,
including: - Tax name/type. - Tax rate. - Inclusive or exclusive pricing
treatment. - Effective dates. - Applicability to resort charges, food
and additional services, as configured.

Tax configuration must be validated against applicable legal and
accounting requirements before production use. The application must
retain the tax calculation applied to each confirmed booking.

## 11. Voice Enquiry and Booking

Voice bookings are created by authorized resort staff.

The staff enquiry screen should capture: - Customer name. - Mobile
number. - Enquiry date and time. - Requested check-in and check-out
dates. - Guest count, including adults and children where relevant. -
Food requirements. - Availability result. - Quoted price. - Enquiry
status. - Follow-up date and remarks. - Assigned staff member.

Staff must use the central availability and pricing engines. A voice
enquiry must not bypass inventory protection or payment verification.

## 12. WhatsApp Enquiry and Booking

WhatsApp must support automated initial enquiry handling and human
handover.

### 12.1 Automated workflow

1.  Customer sends a WhatsApp message.
2.  System creates or identifies the customer enquiry.
3.  Chatbot captures dates, guest count and requirements.
4.  Backend checks availability.
5.  Pricing engine calculates the applicable price.
6.  System presents booking and payment options.
7.  Customer proceeds to payment.
8.  Backend verifies payment and confirms the booking.
9.  Confirmation is sent through WhatsApp.

### 12.2 Human handover

The chatbot must transfer an enquiry to a staff member when: - The
customer requests a human. - The question cannot be answered from
approved information. - The request requires an exception or
administrator decision. - An integration or booking operation fails and
staff intervention is needed.

The system must record the conversation, handover reason, assigned staff
member and follow-up status.

WhatsApp integration must use the official WhatsApp Business Platform
and comply with its messaging-window and template requirements.

## 13. Database and Configuration Requirements

The following entities are required as a baseline. Final table names and
normalization will be defined in the technical design.

  -----------------------------------------------------------------------
  Entity/Table                        Purpose
  ----------------------------------- -----------------------------------
  resorts                             Resort master information

  resort_configuration                Occupancy, check-in/check-out and
                                      resort settings

  customers                           Customer profiles

  users                               Application users

  roles                               User roles

  permissions                         Role permissions

  bookings                            Booking master

  booking_guests                      Guest details

  booking_status_history              Booking status audit trail

  booking_price_details               Confirmed price snapshot

  pricing_rules                       Dynamic pricing rules

  special_dates                       Festivals, holidays and special
                                      dates

  payments                            Payment transactions

  refunds                             Refund transactions

  cancellation_policies               Cancellation policy master

  cancellation_policy_tiers           Up to nine cancellation tiers per
                                      policy

  food_meals                          Breakfast, lunch and dinner

  food_menu_options                   Up to nine options per meal

  food_pricing_rules                  Food pricing configuration

  booking_food_preferences            Date-wise meal selections

  guest_pricing_rules                 Additional guest charges

  tax_configuration                   Tax rules and effective dates

  booking_holds                       Temporary inventory reservations

  booking_payment_schedule            Payment deadlines and outstanding
                                      balances

  enquiries                           Customer enquiries

  voice_enquiries                     Voice enquiry details

  whatsapp_conversations              WhatsApp conversation history

  whatsapp_messages                   Individual WhatsApp messages

  enquiry_assignments                 Human handover and staff assignment

  notifications                       Notification history

  audit_logs                          User and system activity
  -----------------------------------------------------------------------

Configuration changes must be auditable, including who changed a value,
when it changed and the previous and new values.

## 14. Mandatory Business and Technical Rules

1.  Occupancy limits must not be hardcoded.
2.  Resort pricing must be database-driven and configurable.
3.  Cancellation percentages must be configurable.
4.  A cancellation policy may contain no more than nine tiers.
5.  Each meal may contain no more than nine active/configured menu
    options under the agreed rule.
6.  The advance amount is ₹1,000 initially and is non-refundable; the
    amount remains configurable.
7.  Booking holds expire after 10 minutes.
8.  Payment success must be verified server-side.
9.  Overlapping confirmed bookings for the same resort must be prevented
    at the database transaction level.
10. Active booking holds must also protect the requested inventory
    dates.
11. Confirmed booking prices and cancellation terms must be retained as
    snapshots.
12. WhatsApp and voice enquiries must use the same central booking
    engine.
13. Booking and payment operations must be transaction-safe and
    idempotent.
14. All sensitive administrative changes and financial actions must be
    audited.

## 15. Development Priorities

  -----------------------------------------------------------------------
  Priority                Component               Expected Deliverable
  ----------------------- ----------------------- -----------------------
  P0                      Database architecture   PostgreSQL schema and
                                                  ERD

  P0                      Booking engine          Availability, holds and
                                                  concurrency control

  P0                      Pricing engine          Dynamic pricing and
                                                  additional guest
                                                  charges

  P0                      Payment engine          Advance, full payment
                                                  and balance collection

  P0                      Cancellation engine     Configurable refund
                                                  calculation, maximum
                                                  nine tiers

  P1                      Food management         Configurable menus and
                                                  food pricing

  P1                      WhatsApp integration    Automated enquiry and
                                                  human handover

  P1                      Voice enquiry           Staff enquiry and
                                                  booking interface

  P1                      Admin portal            Configuration and
                                                  operational dashboard

  P2                      Mobile application      Customer and staff
                                                  mobile interfaces

  P2                      Reporting               Revenue, occupancy and
                                                  operational reports
  -----------------------------------------------------------------------

## 16. Acceptance Criteria

The solution will be accepted against at least the following business
scenarios:

1.  Administrator can change maximum occupancy without a code change.
2.  System supports one-night and multi-night bookings.
3.  System prevents overlapping confirmed bookings.
4.  A 10-minute hold expires and releases inventory when payment is not
    completed, subject to safe handling of payment callbacks.
5.  A booking is confirmed only after verified successful payment.
6.  The system supports the ₹1,000 non-refundable advance payment
    option.
7.  The system supports full payment at booking.
8.  Administrator can configure the balance payment deadline.
9.  Administrator can configure up to nine cancellation tiers.
10. Refund calculations follow the applicable policy and exclude the
    non-refundable advance.
11. Administrator can configure up to nine menu options for each of
    breakfast, lunch and dinner.
12. Food prices can be configured as complimentary, per-person or
    fixed-package pricing.
13. Food selections can be captured separately for each date of a
    multi-night booking.
14. Administrator can configure food selection deadlines.
15. Administrator can configure tax treatment and additional guest
    charges.
16. Staff can create bookings from voice enquiries.
17. WhatsApp can capture enquiries, provide approved booking information
    and hand over to staff.
18. WhatsApp and staff-created bookings use the same availability and
    pricing rules.
19. Changes to configuration do not silently alter already confirmed
    booking prices or cancellation terms.
20. Concurrent booking attempts for overlapping dates cannot result in
    two confirmed bookings.

## 17. Open Items Requiring Business Approval

The requirements below remain to be finalized before implementation.
They should not be assumed by developers.

  ------------------------------------------------------------------------
                           No. Open Item             Decision Required
  ---------------------------- --------------------- ---------------------
                             1 Standard occupancy    Whether a standard
                                                     guest count is needed
                                                     for base pricing

                             2 Adult/child           Age thresholds for
                               definitions           adult and child
                                                     classification

                             3 Balance deadline      Exact default
                                                     deadline and
                                                     consequences of
                                                     non-payment

                             4 Cancellation          Exact tier ranges and
                               boundaries            treatment at boundary
                                                     timestamps

                             5 Refundable amount     Treatment of taxes,
                                                     food, add-ons and
                                                     payment gateway fees

                             6 Food pricing          Whether meal prices
                                                     are per person, per
                                                     meal or package-based
                                                     for each option

                             7 Food deadline         Default selection
                                                     deadline and whether
                                                     late changes can be
                                                     approved

                             8 Tax rules             Applicable tax rates
                                                     and
                                                     inclusive/exclusive
                                                     treatment, confirmed
                                                     by the
                                                     business/accountant

                             9 Additional guest      Charge basis,
                               charges               thresholds and
                                                     whether adult/child
                                                     rates differ

                            10 Payment gateway       Provider selection
                                                     and supported payment
                                                     methods

                            11 WhatsApp provider     Official Business
                                                     Platform setup and
                                                     number ownership

                            12 Booking hold/payment  Business handling
                               race                  when payment succeeds
                                                     after a hold has
                                                     expired and another
                                                     customer has secured
                                                     the dates
  ------------------------------------------------------------------------

------------------------------------------------------------------------

## 18. Architecture Recommendation

A modular monolithic architecture is recommended for the initial
single-resort deployment.

Suggested technology baseline: - Backend: Python FastAPI. - Web
frontend: React. - Mobile application: React Native. - Database:
PostgreSQL. - Cache and temporary coordination: Redis. - Background
processing: Celery or an equivalent worker. - Authentication: Keycloak
or an equivalent secure identity provider. - Containerization: Docker. -
CI/CD: GitHub Actions. - WhatsApp: Official WhatsApp Business
Platform. - Payment gateway: To be selected by the business.

The highest-risk components are the booking/inventory engine, payment
processing and cancellation/refund engine. These should be designed and
tested before the customer-facing web and mobile workflows are
finalized.

**Architecture principle:** Business rules such as occupancy, pricing,
payment deadlines, cancellation tiers, food menus, taxes and additional
guest charges must be configuration-driven wherever specified in this
BRD.
