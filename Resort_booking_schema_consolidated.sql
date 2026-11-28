-- Resort Booking Management System: consolidated schema
-- Generated 27 Nov 2026 by running the Part B DDL of
-- Resort_Booking_Development_Specification_v2.0.md in order on PostgreSQL 16
-- (baseline B6.2-B6.11, extensions B6.12, indexes B7) and dumping the result.
-- Reference for the first Alembic migrations; do not apply directly to production.
-- Prerequisites: run as the migration role; create the runtime role first.

CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
-- CREATE ROLE resort_app_runtime;  -- name per B10; needed for the GRANT/REVOKE statements below

--
--
-- PostgreSQL database dump
--


-- Dumped from database version 16.15 (Ubuntu 16.15-0ubuntu0.24.04.1)
-- Dumped by pg_dump version 16.15 (Ubuntu 16.15-0ubuntu0.24.04.1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: resort_app; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA resort_app;


--
-- Name: allocation_kind; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.allocation_kind AS ENUM (
    'BOOKING',
    'DATE_BLOCK'
);


--
-- Name: allocation_status; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.allocation_status AS ENUM (
    'HELD',
    'CONFIRMED',
    'RELEASED',
    'EXPIRED'
);


--
-- Name: booking_payment_state; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.booking_payment_state AS ENUM (
    'NOT_PAID',
    'ADVANCE_PAID',
    'FULLY_PAID',
    'ADDITIONAL_DUE',
    'OVERDUE',
    'REFUND_DUE',
    'PARTIALLY_REFUNDED',
    'REFUNDED',
    'NEEDS_REVIEW'
);


--
-- Name: booking_status; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.booking_status AS ENUM (
    'PENDING_PAYMENT',
    'CONFIRMED',
    'CHECKED_IN',
    'CHECKED_OUT',
    'CANCELLED',
    'NO_SHOW',
    'EXPIRED'
);


--
-- Name: enquiry_channel; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.enquiry_channel AS ENUM (
    'VOICE',
    'WHATSAPP',
    'WEB',
    'MOBILE',
    'WALK_IN'
);


--
-- Name: meal_type; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.meal_type AS ENUM (
    'BREAKFAST',
    'LUNCH',
    'DINNER'
);


--
-- Name: payment_kind; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.payment_kind AS ENUM (
    'ADVANCE',
    'BALANCE',
    'FULL',
    'ADDITIONAL'
);


--
-- Name: payment_method; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.payment_method AS ENUM (
    'UPI',
    'CARD',
    'NET_BANKING',
    'WALLET',
    'BANK_TRANSFER',
    'CASH',
    'OTHER'
);


--
-- Name: payment_status; Type: TYPE; Schema: resort_app; Owner: -
--

CREATE TYPE resort_app.payment_status AS ENUM (
    'INITIATED',
    'PENDING',
    'SUCCESS',
    'FAILED',
    'PARTIALLY_REFUNDED',
    'REFUNDED',
    'NEEDS_REVIEW',
    'DISPUTED'
);


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: audit_logs; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.audit_logs (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    actor_user_id bigint,
    entity_name character varying(100) NOT NULL,
    entity_id character varying(100) NOT NULL,
    action character varying(30) NOT NULL,
    before_data jsonb,
    after_data jsonb,
    correlation_id character varying(100),
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: audit_logs_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.audit_logs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.audit_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: booking_amendments; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.booking_amendments (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    amendment_type character varying(30) NOT NULL,
    old_values jsonb NOT NULL,
    new_values jsonb NOT NULL,
    old_allocation_id bigint,
    new_allocation_id bigint,
    price_difference numeric(12,2) DEFAULT 0 NOT NULL,
    fee_amount numeric(12,2) DEFAULT 0 NOT NULL,
    lower_cost_refunded boolean,
    old_cancellation_policy_id bigint,
    new_cancellation_policy_id bigint,
    rate_basis character varying(20),
    requested_via resort_app.enquiry_channel NOT NULL,
    performed_by_user_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT booking_amendments_amendment_type_check CHECK (((amendment_type)::text = ANY ((ARRAY['DATES'::character varying, 'GUESTS'::character varying, 'FOOD'::character varying, 'CONTACT'::character varying])::text[]))),
    CONSTRAINT booking_amendments_fee_amount_check CHECK ((fee_amount >= (0)::numeric))
);


--
-- Name: booking_amendments_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.booking_amendments ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.booking_amendments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: booking_food_selections; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.booking_food_selections (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    service_date date NOT NULL,
    meal_id bigint NOT NULL,
    menu_option_id bigint NOT NULL,
    guest_quantity integer NOT NULL,
    special_instructions text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT booking_food_selections_guest_quantity_check CHECK ((guest_quantity >= 0))
);


--
-- Name: booking_food_selections_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.booking_food_selections ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.booking_food_selections_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: booking_guests; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.booking_guests (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    guest_name character varying(160),
    guest_type character varying(20) NOT NULL,
    age_years integer,
    id_document_type character varying(30),
    id_document_number character varying(60),
    id_verified_by_user_id bigint,
    id_verified_at timestamp with time zone,
    CONSTRAINT booking_guests_age_years_check CHECK (((age_years IS NULL) OR (age_years >= 0))),
    CONSTRAINT booking_guests_guest_type_check CHECK (((guest_type)::text = ANY ((ARRAY['ADULT'::character varying, 'CHILD'::character varying])::text[])))
);


--
-- Name: booking_guests_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.booking_guests ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.booking_guests_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: booking_payment_schedule; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.booking_payment_schedule (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    payment_component character varying(20) NOT NULL,
    due_at timestamp with time zone NOT NULL,
    amount_due numeric(12,2) NOT NULL,
    amount_paid numeric(12,2) DEFAULT 0 NOT NULL,
    status character varying(20) DEFAULT 'PENDING'::character varying NOT NULL,
    CONSTRAINT booking_payment_schedule_amount_due_check CHECK ((amount_due >= (0)::numeric)),
    CONSTRAINT booking_payment_schedule_amount_paid_check CHECK ((amount_paid >= (0)::numeric)),
    CONSTRAINT booking_payment_schedule_check CHECK ((amount_paid <= amount_due)),
    CONSTRAINT booking_payment_schedule_payment_component_check CHECK (((payment_component)::text = ANY ((ARRAY['ADVANCE'::character varying, 'BALANCE'::character varying, 'FULL'::character varying, 'ADDITIONAL'::character varying])::text[]))),
    CONSTRAINT booking_payment_schedule_status_check CHECK (((status)::text = ANY ((ARRAY['PENDING'::character varying, 'PARTIALLY_PAID'::character varying, 'PAID'::character varying, 'OVERDUE'::character varying, 'WAIVED'::character varying])::text[])))
);


--
-- Name: booking_payment_schedule_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.booking_payment_schedule ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.booking_payment_schedule_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: booking_payment_state_history; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.booking_payment_state_history (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    old_state resort_app.booking_payment_state,
    new_state resort_app.booking_payment_state NOT NULL,
    amount_paid numeric(12,2) NOT NULL,
    amount_due numeric(12,2) NOT NULL,
    source character varying(20) NOT NULL,
    source_ref character varying(120),
    changed_by_user_id bigint,
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT booking_payment_state_history_source_check CHECK (((source)::text = ANY ((ARRAY['PAYMENT'::character varying, 'REFUND'::character varying, 'AMENDMENT'::character varying, 'CANCELLATION'::character varying, 'RECONCILIATION'::character varying, 'SCHEDULER'::character varying, 'STAFF'::character varying])::text[])))
);


--
-- Name: booking_payment_state_history_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.booking_payment_state_history ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.booking_payment_state_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: booking_price_lines; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.booking_price_lines (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    service_date date NOT NULL,
    line_type character varying(30) NOT NULL,
    description character varying(200) NOT NULL,
    quantity numeric(10,2) DEFAULT 1 NOT NULL,
    unit_amount numeric(12,2) NOT NULL,
    tax_amount numeric(12,2) DEFAULT 0 NOT NULL,
    line_total numeric(12,2) NOT NULL,
    source_rule_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT booking_price_lines_line_total_check CHECK ((line_total >= (0)::numeric)),
    CONSTRAINT booking_price_lines_quantity_check CHECK ((quantity >= (0)::numeric)),
    CONSTRAINT booking_price_lines_tax_amount_check CHECK ((tax_amount >= (0)::numeric)),
    CONSTRAINT booking_price_lines_unit_amount_check CHECK ((unit_amount >= (0)::numeric))
);


--
-- Name: booking_price_lines_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.booking_price_lines ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.booking_price_lines_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: booking_status_history; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.booking_status_history (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    old_status resort_app.booking_status,
    new_status resort_app.booking_status NOT NULL,
    changed_by_user_id bigint,
    change_reason text,
    changed_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: booking_status_history_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.booking_status_history ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.booking_status_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: booking_terms_acceptance; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.booking_terms_acceptance (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    terms_version_id bigint NOT NULL,
    accepted_via resort_app.enquiry_channel NOT NULL,
    accepted_by character varying(20) NOT NULL,
    staff_user_id bigint,
    rendered_content text NOT NULL,
    accepted_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT booking_terms_acceptance_accepted_by_check CHECK (((accepted_by)::text = ANY ((ARRAY['CUSTOMER'::character varying, 'STAFF_VERBAL'::character varying])::text[])))
);


--
-- Name: booking_terms_acceptance_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.booking_terms_acceptance ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.booking_terms_acceptance_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: bookings; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.bookings (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    customer_id bigint NOT NULL,
    enquiry_id bigint,
    inventory_allocation_id bigint NOT NULL,
    booking_reference character varying(30) NOT NULL,
    check_in date NOT NULL,
    check_out date NOT NULL,
    guest_count integer NOT NULL,
    adult_count integer NOT NULL,
    child_count integer NOT NULL,
    status resort_app.booking_status DEFAULT 'PENDING_PAYMENT'::resort_app.booking_status NOT NULL,
    booking_channel resort_app.enquiry_channel NOT NULL,
    cancellation_policy_snapshot jsonb,
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    confirmed_at timestamp with time zone,
    cancelled_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    cancellation_policy_id bigint,
    idempotency_key character varying(120),
    created_by_user_id bigint,
    subtotal_amount numeric(12,2),
    discount_amount numeric(12,2) DEFAULT 0 NOT NULL,
    tax_amount numeric(12,2),
    total_amount numeric(12,2),
    non_refundable_amount numeric(12,2),
    cancelled_by character varying(20),
    cancellation_reason text,
    checked_in_at timestamp with time zone,
    checked_out_at timestamp with time zone,
    payment_state resort_app.booking_payment_state DEFAULT 'NOT_PAID'::resort_app.booking_payment_state NOT NULL,
    amount_paid numeric(12,2) DEFAULT 0 NOT NULL,
    amount_refunded numeric(12,2) DEFAULT 0 NOT NULL,
    amount_due numeric(12,2) DEFAULT 0 NOT NULL,
    next_due_at timestamp with time zone,
    payment_state_updated_at timestamp with time zone,
    date_change_count smallint DEFAULT 0 NOT NULL,
    CONSTRAINT bookings_adult_count_check CHECK ((adult_count >= 0)),
    CONSTRAINT bookings_amount_paid_check CHECK ((amount_paid >= (0)::numeric)),
    CONSTRAINT bookings_amount_refunded_check CHECK ((amount_refunded >= (0)::numeric)),
    CONSTRAINT bookings_cancelled_by_check CHECK (((cancelled_by)::text = ANY ((ARRAY['CUSTOMER'::character varying, 'STAFF_FOR_CUSTOMER'::character varying, 'RESORT'::character varying])::text[]))),
    CONSTRAINT bookings_check CHECK ((check_out > check_in)),
    CONSTRAINT bookings_check1 CHECK ((guest_count = (adult_count + child_count))),
    CONSTRAINT bookings_child_count_check CHECK ((child_count >= 0)),
    CONSTRAINT bookings_date_change_count_check CHECK ((date_change_count >= 0)),
    CONSTRAINT bookings_discount_amount_check CHECK ((discount_amount >= (0)::numeric)),
    CONSTRAINT bookings_guest_count_check CHECK ((guest_count > 0)),
    CONSTRAINT chk_confirmed_totals CHECK (((status = 'PENDING_PAYMENT'::resort_app.booking_status) OR (status = 'EXPIRED'::resort_app.booking_status) OR ((total_amount IS NOT NULL) AND (cancellation_policy_id IS NOT NULL))))
);


--
-- Name: bookings_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.bookings ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.bookings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: cancellation_policies; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.cancellation_policies (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    policy_name character varying(120) NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    effective_from date NOT NULL,
    effective_to date,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT cancellation_policies_check CHECK (((effective_to IS NULL) OR (effective_to >= effective_from)))
);


--
-- Name: cancellation_policies_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.cancellation_policies ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.cancellation_policies_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: cancellation_policy_tiers; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.cancellation_policy_tiers (
    id bigint NOT NULL,
    policy_id bigint NOT NULL,
    tier_number smallint NOT NULL,
    min_hours_before_checkin numeric(8,2) NOT NULL,
    max_hours_before_checkin numeric(8,2),
    refund_percentage numeric(5,2) NOT NULL,
    applies_to character varying(20) NOT NULL,
    CONSTRAINT cancellation_policy_tiers_applies_to_check CHECK (((applies_to)::text = ANY ((ARRAY['ADVANCE'::character varying, 'FULL_PAYMENT'::character varying, 'BOTH'::character varying])::text[]))),
    CONSTRAINT cancellation_policy_tiers_check CHECK (((max_hours_before_checkin IS NULL) OR (max_hours_before_checkin > min_hours_before_checkin))),
    CONSTRAINT cancellation_policy_tiers_min_hours_before_checkin_check CHECK ((min_hours_before_checkin >= (0)::numeric)),
    CONSTRAINT cancellation_policy_tiers_refund_percentage_check CHECK (((refund_percentage >= (0)::numeric) AND (refund_percentage <= (100)::numeric))),
    CONSTRAINT cancellation_policy_tiers_tier_number_check CHECK (((tier_number >= 1) AND (tier_number <= 9)))
);


--
-- Name: cancellation_policy_tiers_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.cancellation_policy_tiers ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.cancellation_policy_tiers_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: chatbot_knowledge_articles; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.chatbot_knowledge_articles (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    topic character varying(120) NOT NULL,
    language_code character varying(10) DEFAULT 'en'::character varying NOT NULL,
    approved_answer text NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    approved_by_user_id bigint,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: chatbot_knowledge_articles_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.chatbot_knowledge_articles ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.chatbot_knowledge_articles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: customer_consents; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.customer_consents (
    id bigint NOT NULL,
    customer_id bigint NOT NULL,
    consent_type character varying(30) NOT NULL,
    granted boolean NOT NULL,
    channel resort_app.enquiry_channel NOT NULL,
    notice_version character varying(30),
    recorded_by_user_id bigint,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT customer_consents_consent_type_check CHECK (((consent_type)::text = ANY ((ARRAY['PRIVACY_NOTICE'::character varying, 'WHATSAPP_OPT_IN'::character varying, 'MARKETING'::character varying])::text[])))
);


--
-- Name: customer_consents_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.customer_consents ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.customer_consents_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: customers; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.customers (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    full_name character varying(160) NOT NULL,
    mobile_e164 character varying(20) NOT NULL,
    email character varying(254),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    mobile_verified_at timestamp with time zone,
    merged_into_customer_id bigint,
    anonymised_at timestamp with time zone
);


--
-- Name: customers_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.customers ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.customers_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: data_subject_requests; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.data_subject_requests (
    id bigint NOT NULL,
    customer_id bigint NOT NULL,
    request_type character varying(20) NOT NULL,
    status character varying(20) DEFAULT 'OPEN'::character varying NOT NULL,
    resolution_notes text,
    handled_by_user_id bigint,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    closed_at timestamp with time zone,
    CONSTRAINT data_subject_requests_request_type_check CHECK (((request_type)::text = ANY ((ARRAY['ACCESS'::character varying, 'CORRECTION'::character varying, 'DELETION'::character varying, 'WITHDRAW_CONSENT'::character varying])::text[]))),
    CONSTRAINT data_subject_requests_status_check CHECK (((status)::text = ANY ((ARRAY['OPEN'::character varying, 'COMPLETED'::character varying, 'REJECTED'::character varying])::text[])))
);


--
-- Name: data_subject_requests_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.data_subject_requests ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.data_subject_requests_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: discount_rules; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.discount_rules (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    code character varying(40),
    discount_type character varying(12) NOT NULL,
    value numeric(12,2) NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    max_uses integer,
    is_active boolean DEFAULT true NOT NULL,
    CONSTRAINT discount_rules_discount_type_check CHECK (((discount_type)::text = ANY ((ARRAY['PERCENT'::character varying, 'FIXED'::character varying])::text[]))),
    CONSTRAINT discount_rules_value_check CHECK ((value > (0)::numeric))
);


--
-- Name: discount_rules_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.discount_rules ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.discount_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: enquiries; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.enquiries (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    customer_id bigint,
    channel resort_app.enquiry_channel NOT NULL,
    requested_check_in date,
    requested_check_out date,
    guest_count integer,
    enquiry_status character varying(30) DEFAULT 'OPEN'::character varying NOT NULL,
    enquiry_notes text,
    assigned_user_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT enquiries_check CHECK (((requested_check_out IS NULL) OR (requested_check_in IS NULL) OR (requested_check_out > requested_check_in))),
    CONSTRAINT enquiries_guest_count_check CHECK (((guest_count IS NULL) OR (guest_count > 0)))
);


--
-- Name: enquiries_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.enquiries ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.enquiries_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: enquiry_assignments; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.enquiry_assignments (
    id bigint NOT NULL,
    enquiry_id bigint NOT NULL,
    assigned_user_id bigint NOT NULL,
    assigned_by_user_id bigint,
    assignment_reason text,
    assigned_at timestamp with time zone DEFAULT now() NOT NULL,
    released_at timestamp with time zone
);


--
-- Name: enquiry_assignments_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.enquiry_assignments ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.enquiry_assignments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: food_meals; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.food_meals (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    meal_type resort_app.meal_type NOT NULL,
    display_name character varying(80) NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    available_on_arrival_day boolean,
    available_on_departure_day boolean
);


--
-- Name: food_meals_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.food_meals ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.food_meals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: food_menu_options; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.food_menu_options (
    id bigint NOT NULL,
    meal_id bigint NOT NULL,
    option_number smallint NOT NULL,
    option_name character varying(120) NOT NULL,
    description text,
    is_active boolean DEFAULT true NOT NULL,
    CONSTRAINT food_menu_options_option_number_check CHECK (((option_number >= 1) AND (option_number <= 9)))
);


--
-- Name: food_menu_options_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.food_menu_options ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.food_menu_options_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: food_pricing_rules; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.food_pricing_rules (
    id bigint NOT NULL,
    menu_option_id bigint NOT NULL,
    pricing_type character varying(20) NOT NULL,
    amount numeric(12,2) DEFAULT 0 NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    superseded_at timestamp with time zone,
    supersedes_id bigint,
    CONSTRAINT food_pricing_rules_amount_check CHECK ((amount >= (0)::numeric)),
    CONSTRAINT food_pricing_rules_check CHECK (((valid_to IS NULL) OR (valid_to >= valid_from))),
    CONSTRAINT food_pricing_rules_pricing_type_check CHECK (((pricing_type)::text = ANY ((ARRAY['COMPLIMENTARY'::character varying, 'PER_PERSON'::character varying, 'FIXED_PACKAGE'::character varying])::text[])))
);


--
-- Name: food_pricing_rules_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.food_pricing_rules ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.food_pricing_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: food_selection_overrides; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.food_selection_overrides (
    id bigint NOT NULL,
    booking_food_selection_id bigint NOT NULL,
    requested_by_user_id bigint,
    approved_by_user_id bigint NOT NULL,
    reason text NOT NULL,
    approved_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT food_selection_overrides_check CHECK (((requested_by_user_id IS NULL) OR (approved_by_user_id <> requested_by_user_id)))
);


--
-- Name: food_selection_overrides_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.food_selection_overrides ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.food_selection_overrides_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: guest_charge_rules; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.guest_charge_rules (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    rule_name character varying(120) NOT NULL,
    guest_type character varying(20) NOT NULL,
    included_guest_count integer DEFAULT 0 NOT NULL,
    charge_per_guest numeric(12,2) NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    is_active boolean DEFAULT true NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    superseded_at timestamp with time zone,
    supersedes_id bigint,
    CONSTRAINT guest_charge_rules_charge_per_guest_check CHECK ((charge_per_guest >= (0)::numeric)),
    CONSTRAINT guest_charge_rules_check CHECK (((valid_to IS NULL) OR (valid_to >= valid_from))),
    CONSTRAINT guest_charge_rules_guest_type_check CHECK (((guest_type)::text = ANY ((ARRAY['ADULT'::character varying, 'CHILD'::character varying, 'ANY'::character varying])::text[]))),
    CONSTRAINT guest_charge_rules_included_guest_count_check CHECK ((included_guest_count >= 0))
);


--
-- Name: guest_charge_rules_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.guest_charge_rules ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.guest_charge_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: inventory_allocations; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.inventory_allocations (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    stay_dates daterange NOT NULL,
    status resort_app.allocation_status NOT NULL,
    hold_expires_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    allocation_kind resort_app.allocation_kind DEFAULT 'BOOKING'::resort_app.allocation_kind NOT NULL,
    block_reason text,
    created_by_user_id bigint,
    customer_id bigint,
    CONSTRAINT chk_block_reason CHECK (((allocation_kind <> 'DATE_BLOCK'::resort_app.allocation_kind) OR (block_reason IS NOT NULL))),
    CONSTRAINT inventory_allocations_check CHECK ((((status = 'HELD'::resort_app.allocation_status) AND (hold_expires_at IS NOT NULL)) OR (status <> 'HELD'::resort_app.allocation_status))),
    CONSTRAINT inventory_allocations_stay_dates_check CHECK ((NOT isempty(stay_dates))),
    CONSTRAINT inventory_allocations_stay_dates_check1 CHECK ((lower_inc(stay_dates) AND (NOT upper_inc(stay_dates))))
);


--
-- Name: inventory_allocations_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.inventory_allocations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.inventory_allocations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: invoice_sequences; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.invoice_sequences (
    resort_id bigint NOT NULL,
    financial_year character varying(9) NOT NULL,
    document_type character varying(12) NOT NULL,
    next_number bigint DEFAULT 1 NOT NULL,
    CONSTRAINT invoice_sequences_document_type_check CHECK (((document_type)::text = ANY ((ARRAY['INVOICE'::character varying, 'CREDIT_NOTE'::character varying])::text[])))
);


--
-- Name: invoices; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.invoices (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    document_type character varying(12) NOT NULL,
    document_number character varying(40) NOT NULL,
    original_invoice_id bigint,
    taxable_amount numeric(12,2) NOT NULL,
    tax_amount numeric(12,2) NOT NULL,
    total_amount numeric(12,2) NOT NULL,
    tax_breakdown jsonb NOT NULL,
    issued_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT invoices_check CHECK ((((document_type)::text = 'INVOICE'::text) OR (original_invoice_id IS NOT NULL))),
    CONSTRAINT invoices_document_type_check CHECK (((document_type)::text = ANY ((ARRAY['INVOICE'::character varying, 'CREDIT_NOTE'::character varying])::text[])))
);


--
-- Name: invoices_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.invoices ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.invoices_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: notification_templates; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.notification_templates (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    event_code character varying(60) NOT NULL,
    channel character varying(12) NOT NULL,
    language_code character varying(10) DEFAULT 'en'::character varying NOT NULL,
    provider_template_name character varying(120),
    body text NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    CONSTRAINT notification_templates_channel_check CHECK (((channel)::text = ANY ((ARRAY['WHATSAPP'::character varying, 'SMS'::character varying, 'EMAIL'::character varying, 'STAFF_APP'::character varying])::text[])))
);


--
-- Name: notification_templates_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.notification_templates ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.notification_templates_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: notifications; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.notifications (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    booking_id bigint,
    customer_id bigint,
    event_code character varying(60) NOT NULL,
    channel character varying(12) NOT NULL,
    dedupe_key character varying(160) NOT NULL,
    payload jsonb NOT NULL,
    status character varying(20) DEFAULT 'PENDING'::character varying NOT NULL,
    attempts smallint DEFAULT 0 NOT NULL,
    next_attempt_at timestamp with time zone DEFAULT now() NOT NULL,
    provider_message_id character varying(160),
    last_error character varying(300),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    sent_at timestamp with time zone,
    CONSTRAINT notifications_status_check CHECK (((status)::text = ANY ((ARRAY['PENDING'::character varying, 'SENT'::character varying, 'DELIVERED'::character varying, 'READ'::character varying, 'FAILED'::character varying, 'SKIPPED_NO_CONSENT'::character varying])::text[])))
);


--
-- Name: notifications_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.notifications ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.notifications_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: payment_disputes; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.payment_disputes (
    id bigint NOT NULL,
    payment_id bigint NOT NULL,
    provider_dispute_id character varying(120),
    amount numeric(12,2) NOT NULL,
    status character varying(20) NOT NULL,
    opened_at timestamp with time zone DEFAULT now() NOT NULL,
    closed_at timestamp with time zone,
    CONSTRAINT payment_disputes_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT payment_disputes_status_check CHECK (((status)::text = ANY ((ARRAY['OPEN'::character varying, 'WON'::character varying, 'LOST'::character varying, 'ACCEPTED'::character varying])::text[])))
);


--
-- Name: payment_disputes_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.payment_disputes ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.payment_disputes_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: payment_links; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.payment_links (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    payment_id bigint,
    purpose character varying(12) NOT NULL,
    provider character varying(40) NOT NULL,
    provider_link_id character varying(120),
    short_url character varying(300),
    amount numeric(12,2) NOT NULL,
    status character varying(12) DEFAULT 'CREATED'::character varying NOT NULL,
    sent_via_whatsapp boolean DEFAULT false NOT NULL,
    sent_via_email boolean DEFAULT false NOT NULL,
    created_by_user_id bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    CONSTRAINT payment_links_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT payment_links_check CHECK (((expires_at >= (created_at + '00:15:00'::interval)) AND (expires_at <= (created_at + '1 day'::interval)))),
    CONSTRAINT payment_links_check1 CHECK ((sent_via_whatsapp OR sent_via_email)),
    CONSTRAINT payment_links_purpose_check CHECK (((purpose)::text = ANY ((ARRAY['BOOKING'::character varying, 'BALANCE'::character varying, 'ADDITIONAL'::character varying])::text[]))),
    CONSTRAINT payment_links_status_check CHECK (((status)::text = ANY ((ARRAY['CREATED'::character varying, 'PAID'::character varying, 'EXPIRED'::character varying, 'CANCELLED'::character varying])::text[])))
);


--
-- Name: payment_links_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.payment_links ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.payment_links_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: payment_reconciliation_items; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.payment_reconciliation_items (
    id bigint NOT NULL,
    settlement_date date NOT NULL,
    payment_id bigint,
    refund_id bigint,
    provider_reference character varying(120),
    mismatch_type character varying(30) NOT NULL,
    status character varying(20) DEFAULT 'OPEN'::character varying NOT NULL,
    resolved_by_user_id bigint,
    resolution_notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT payment_reconciliation_items_mismatch_type_check CHECK (((mismatch_type)::text = ANY ((ARRAY['MISSING_IN_SYSTEM'::character varying, 'MISSING_AT_PROVIDER'::character varying, 'AMOUNT_MISMATCH'::character varying, 'STATUS_MISMATCH'::character varying, 'LATE_SUCCESS'::character varying])::text[]))),
    CONSTRAINT payment_reconciliation_items_status_check CHECK (((status)::text = ANY ((ARRAY['OPEN'::character varying, 'RESOLVED'::character varying, 'WRITTEN_OFF'::character varying])::text[])))
);


--
-- Name: payment_reconciliation_items_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.payment_reconciliation_items ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.payment_reconciliation_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: payments; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.payments (
    id bigint NOT NULL,
    booking_id bigint NOT NULL,
    payment_kind resort_app.payment_kind NOT NULL,
    provider character varying(40) NOT NULL,
    provider_order_id character varying(120),
    provider_payment_id character varying(120),
    idempotency_key character varying(120) NOT NULL,
    amount numeric(12,2) NOT NULL,
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    status resort_app.payment_status DEFAULT 'INITIATED'::resort_app.payment_status NOT NULL,
    verified_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    method resort_app.payment_method,
    is_offline boolean DEFAULT false NOT NULL,
    offline_reference character varying(120),
    recorded_by_user_id bigint,
    verified_by_user_id bigint,
    failure_reason character varying(200),
    provider_order_expires_at timestamp with time zone,
    gateway_payload jsonb,
    CONSTRAINT chk_offline_verify CHECK (((NOT is_offline) OR (verified_by_user_id IS NULL) OR (verified_by_user_id <> recorded_by_user_id))),
    CONSTRAINT payments_amount_check CHECK ((amount > (0)::numeric))
);


--
-- Name: payments_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.payments ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.payments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: permissions; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.permissions (
    id bigint NOT NULL,
    permission_code character varying(80) NOT NULL,
    description character varying(200) NOT NULL
);


--
-- Name: permissions_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.permissions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.permissions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: pricing_rules; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.pricing_rules (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    rule_name character varying(120) NOT NULL,
    rule_type character varying(30) NOT NULL,
    priority integer NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    day_of_week smallint,
    nightly_rate numeric(12,2) NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    special_date_id bigint,
    min_nights smallint,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    superseded_at timestamp with time zone,
    supersedes_id bigint,
    CONSTRAINT chk_pr_hist CHECK (((superseded_at IS NULL) OR (superseded_at >= recorded_at))),
    CONSTRAINT chk_rule_type CHECK (((rule_type)::text = ANY ((ARRAY['BASE'::character varying, 'WEEKDAY'::character varying, 'WEEKEND'::character varying, 'SPECIAL_DATE'::character varying, 'SEASON'::character varying, 'DATE_OVERRIDE'::character varying])::text[]))),
    CONSTRAINT pricing_rules_check CHECK (((valid_to IS NULL) OR (valid_to >= valid_from))),
    CONSTRAINT pricing_rules_day_of_week_check CHECK (((day_of_week >= 0) AND (day_of_week <= 6))),
    CONSTRAINT pricing_rules_nightly_rate_check CHECK ((nightly_rate >= (0)::numeric))
);


--
-- Name: pricing_rules_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.pricing_rules ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.pricing_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: refunds; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.refunds (
    id bigint NOT NULL,
    payment_id bigint NOT NULL,
    provider_refund_id character varying(120),
    idempotency_key character varying(120) NOT NULL,
    amount numeric(12,2) NOT NULL,
    status character varying(20) NOT NULL,
    reason text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    method resort_app.payment_method,
    initiated_by_user_id bigint,
    approved_by_user_id bigint,
    CONSTRAINT refunds_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT refunds_status_check CHECK (((status)::text = ANY ((ARRAY['PENDING'::character varying, 'PROCESSING'::character varying, 'SUCCESS'::character varying, 'FAILED'::character varying])::text[])))
);


--
-- Name: refunds_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.refunds ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.refunds_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: resort_configuration; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.resort_configuration (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    effective_from date NOT NULL,
    effective_to date,
    check_in_time time without time zone DEFAULT '12:00:00'::time without time zone NOT NULL,
    check_out_time time without time zone DEFAULT '11:00:00'::time without time zone NOT NULL,
    max_total_guests integer NOT NULL,
    max_adults integer,
    max_children integer,
    advance_amount numeric(12,2) DEFAULT 1000 NOT NULL,
    hold_duration_minutes integer DEFAULT 10 NOT NULL,
    food_selection_cutoff_hours integer DEFAULT 24 NOT NULL,
    balance_due_before_checkin_hours integer,
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    min_total_guests integer,
    standard_guest_count integer,
    min_nights smallint,
    max_nights smallint,
    max_advance_booking_days integer,
    same_day_booking_cutoff time without time zone,
    max_active_holds_per_customer smallint DEFAULT 1 NOT NULL,
    payment_link_validity_minutes integer,
    date_change_cutoff_hours integer,
    max_date_changes smallint,
    date_change_fee_type character varying(10) DEFAULT 'NONE'::character varying NOT NULL,
    date_change_fee_value numeric(12,2) DEFAULT 0 NOT NULL,
    refund_lower_date_change_cost boolean DEFAULT false NOT NULL,
    date_change_horizon_value smallint,
    date_change_horizon_unit character varying(6),
    date_change_rate_basis character varying(20) DEFAULT 'ORIGINAL_RATE_CARD'::character varying NOT NULL,
    balance_deadline_type character varying(20),
    balance_deadline_value integer,
    rounding_rule character varying(30),
    child_max_age smallint DEFAULT 12 NOT NULL,
    visitor_hours_start time without time zone,
    visitor_hours_end time without time zone,
    quiet_hours_start time without time zone,
    quiet_hours_end time without time zone,
    pool_hours_start time without time zone,
    pool_hours_end time without time zone,
    pool_child_supervision_age smallint,
    smoking_cleaning_fee numeric(12,2),
    outside_alcohol_policy character varying(20),
    pet_policy character varying(20),
    CONSTRAINT chk_change_fee CHECK (((((date_change_fee_type)::text = 'NONE'::text) AND (date_change_fee_value = (0)::numeric)) OR ((date_change_fee_type)::text = 'FIXED'::text) OR (((date_change_fee_type)::text = 'PERCENT'::text) AND (date_change_fee_value <= (100)::numeric)))),
    CONSTRAINT chk_horizon CHECK (((date_change_horizon_value IS NULL) = (date_change_horizon_unit IS NULL))),
    CONSTRAINT chk_nights CHECK (((min_nights IS NULL) OR (max_nights IS NULL) OR (max_nights >= min_nights))),
    CONSTRAINT resort_configuration_advance_amount_check CHECK ((advance_amount >= (0)::numeric)),
    CONSTRAINT resort_configuration_balance_deadline_type_check CHECK (((balance_deadline_type)::text = ANY ((ARRAY['IMMEDIATE'::character varying, 'HOURS_BEFORE_CHECKIN'::character varying, 'DAYS_BEFORE_CHECKIN'::character varying, 'CUSTOM'::character varying])::text[]))),
    CONSTRAINT resort_configuration_check CHECK (((effective_to IS NULL) OR (effective_to >= effective_from))),
    CONSTRAINT resort_configuration_child_max_age_check CHECK (((child_max_age >= 0) AND (child_max_age <= 17))),
    CONSTRAINT resort_configuration_date_change_cutoff_hours_check CHECK (((date_change_cutoff_hours IS NULL) OR (date_change_cutoff_hours >= 0))),
    CONSTRAINT resort_configuration_date_change_fee_type_check CHECK (((date_change_fee_type)::text = ANY ((ARRAY['NONE'::character varying, 'FIXED'::character varying, 'PERCENT'::character varying])::text[]))),
    CONSTRAINT resort_configuration_date_change_fee_value_check CHECK ((date_change_fee_value >= (0)::numeric)),
    CONSTRAINT resort_configuration_date_change_horizon_unit_check CHECK (((date_change_horizon_unit)::text = ANY ((ARRAY['WEEKS'::character varying, 'MONTHS'::character varying])::text[]))),
    CONSTRAINT resort_configuration_date_change_horizon_value_check CHECK (((date_change_horizon_value IS NULL) OR (date_change_horizon_value > 0))),
    CONSTRAINT resort_configuration_date_change_rate_basis_check CHECK (((date_change_rate_basis)::text = ANY ((ARRAY['ORIGINAL_AVERAGE'::character varying, 'ORIGINAL_RATE_CARD'::character varying])::text[]))),
    CONSTRAINT resort_configuration_food_selection_cutoff_hours_check CHECK ((food_selection_cutoff_hours >= 0)),
    CONSTRAINT resort_configuration_hold_duration_minutes_check CHECK ((hold_duration_minutes > 0)),
    CONSTRAINT resort_configuration_max_active_holds_per_customer_check CHECK ((max_active_holds_per_customer >= 1)),
    CONSTRAINT resort_configuration_max_adults_check CHECK (((max_adults IS NULL) OR (max_adults >= 0))),
    CONSTRAINT resort_configuration_max_children_check CHECK (((max_children IS NULL) OR (max_children >= 0))),
    CONSTRAINT resort_configuration_max_date_changes_check CHECK (((max_date_changes IS NULL) OR (max_date_changes >= 0))),
    CONSTRAINT resort_configuration_max_nights_check CHECK (((max_nights IS NULL) OR (max_nights >= 1))),
    CONSTRAINT resort_configuration_max_total_guests_check CHECK ((max_total_guests > 0)),
    CONSTRAINT resort_configuration_min_nights_check CHECK (((min_nights IS NULL) OR (min_nights >= 1))),
    CONSTRAINT resort_configuration_min_total_guests_check CHECK (((min_total_guests IS NULL) OR (min_total_guests > 0))),
    CONSTRAINT resort_configuration_outside_alcohol_policy_check CHECK (((outside_alcohol_policy)::text = ANY ((ARRAY['PRIVATE_ROOMS_ONLY'::character varying, 'NOT_PERMITTED'::character varying])::text[]))),
    CONSTRAINT resort_configuration_payment_link_validity_minutes_check CHECK (((payment_link_validity_minutes >= 15) AND (payment_link_validity_minutes <= 1440))),
    CONSTRAINT resort_configuration_pet_policy_check CHECK (((pet_policy)::text = ANY ((ARRAY['NOT_PERMITTED'::character varying, 'PET_FRIENDLY_ROOMS'::character varying])::text[]))),
    CONSTRAINT resort_configuration_smoking_cleaning_fee_check CHECK ((smoking_cleaning_fee >= (0)::numeric))
);


--
-- Name: resort_configuration_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.resort_configuration ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.resort_configuration_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: resorts; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.resorts (
    id bigint NOT NULL,
    name character varying(160) NOT NULL,
    code character varying(40) NOT NULL,
    timezone character varying(64) DEFAULT 'Asia/Kolkata'::character varying NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: resorts_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.resorts ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.resorts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: role_permissions; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.role_permissions (
    role_id bigint NOT NULL,
    permission_id bigint NOT NULL
);


--
-- Name: roles; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.roles (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    role_code character varying(50) NOT NULL,
    role_name character varying(100) NOT NULL
);


--
-- Name: roles_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.roles ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.roles_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: special_dates; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.special_dates (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    date_type character varying(30) NOT NULL,
    label character varying(120) NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    superseded_at timestamp with time zone,
    supersedes_id bigint,
    CONSTRAINT special_dates_check CHECK ((end_date >= start_date)),
    CONSTRAINT special_dates_date_type_check CHECK (((date_type)::text = ANY ((ARRAY['FESTIVAL'::character varying, 'LONG_WEEKEND'::character varying, 'SEASON'::character varying, 'PEAK'::character varying, 'OVERRIDE'::character varying])::text[])))
);


--
-- Name: special_dates_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.special_dates ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.special_dates_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: tax_rules; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.tax_rules (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    tax_name character varying(80) NOT NULL,
    tax_rate numeric(7,4) NOT NULL,
    calculation_mode character varying(12) NOT NULL,
    applies_to character varying(30) NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    is_active boolean DEFAULT true NOT NULL,
    taxable_value_min numeric(12,2),
    taxable_value_max numeric(12,2),
    sac_code character varying(10),
    CONSTRAINT chk_tax_applies CHECK (((applies_to)::text = ANY ((ARRAY['ACCOMMODATION'::character varying, 'FOOD'::character varying, 'GUEST_CHARGE'::character varying, 'SERVICE'::character varying, 'ALL'::character varying])::text[]))),
    CONSTRAINT tax_rules_calculation_mode_check CHECK (((calculation_mode)::text = ANY ((ARRAY['INCLUSIVE'::character varying, 'EXCLUSIVE'::character varying])::text[]))),
    CONSTRAINT tax_rules_check CHECK (((valid_to IS NULL) OR (valid_to >= valid_from))),
    CONSTRAINT tax_rules_tax_rate_check CHECK (((tax_rate >= (0)::numeric) AND (tax_rate <= (100)::numeric)))
);


--
-- Name: tax_rules_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.tax_rules ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.tax_rules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: terms_versions; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.terms_versions (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    document_type character varying(30) NOT NULL,
    version_label character varying(30) NOT NULL,
    content text NOT NULL,
    effective_from timestamp with time zone NOT NULL,
    created_by_user_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT terms_versions_document_type_check CHECK (((document_type)::text = ANY ((ARRAY['TERMS'::character varying, 'HOUSE_RULES'::character varying, 'PRIVACY_NOTICE'::character varying])::text[])))
);


--
-- Name: terms_versions_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.terms_versions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.terms_versions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: user_roles; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.user_roles (
    user_id bigint NOT NULL,
    role_id bigint NOT NULL
);


--
-- Name: users; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.users (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    identity_provider_subject character varying(200) NOT NULL,
    display_name character varying(160) NOT NULL,
    email character varying(254),
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.users ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.users_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: voice_enquiries; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.voice_enquiries (
    enquiry_id bigint NOT NULL,
    caller_mobile_e164 character varying(20) NOT NULL,
    call_started_at timestamp with time zone NOT NULL,
    adult_count integer,
    child_count integer,
    food_requirements text,
    availability_result character varying(20),
    quoted_amount numeric(12,2),
    quote_valid_until timestamp with time zone,
    follow_up_at timestamp with time zone,
    remarks text,
    handled_by_user_id bigint NOT NULL,
    CONSTRAINT voice_enquiries_adult_count_check CHECK (((adult_count IS NULL) OR (adult_count >= 0))),
    CONSTRAINT voice_enquiries_child_count_check CHECK (((child_count IS NULL) OR (child_count >= 0)))
);


--
-- Name: whatsapp_conversations; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.whatsapp_conversations (
    id bigint NOT NULL,
    resort_id bigint NOT NULL,
    customer_id bigint,
    wa_contact_e164 character varying(20) NOT NULL,
    enquiry_id bigint,
    state character varying(20) DEFAULT 'BOT'::character varying NOT NULL,
    handover_reason character varying(40),
    last_inbound_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT whatsapp_conversations_state_check CHECK (((state)::text = ANY ((ARRAY['BOT'::character varying, 'HANDOVER_PENDING'::character varying, 'WITH_STAFF'::character varying, 'CLOSED'::character varying])::text[])))
);


--
-- Name: whatsapp_conversations_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.whatsapp_conversations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.whatsapp_conversations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: whatsapp_messages; Type: TABLE; Schema: resort_app; Owner: -
--

CREATE TABLE resort_app.whatsapp_messages (
    id bigint NOT NULL,
    enquiry_id bigint,
    provider_message_id character varying(160),
    direction character varying(10) NOT NULL,
    message_type character varying(30) NOT NULL,
    message_text text,
    delivery_status character varying(20),
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    conversation_id bigint,
    template_name character varying(120),
    CONSTRAINT whatsapp_messages_direction_check CHECK (((direction)::text = ANY ((ARRAY['INBOUND'::character varying, 'OUTBOUND'::character varying])::text[])))
);


--
-- Name: whatsapp_messages_id_seq; Type: SEQUENCE; Schema: resort_app; Owner: -
--

ALTER TABLE resort_app.whatsapp_messages ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME resort_app.whatsapp_messages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: audit_logs audit_logs_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);


--
-- Name: booking_amendments booking_amendments_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_amendments
    ADD CONSTRAINT booking_amendments_pkey PRIMARY KEY (id);


--
-- Name: booking_food_selections booking_food_selections_booking_id_service_date_meal_id_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_food_selections
    ADD CONSTRAINT booking_food_selections_booking_id_service_date_meal_id_key UNIQUE (booking_id, service_date, meal_id);


--
-- Name: booking_food_selections booking_food_selections_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_food_selections
    ADD CONSTRAINT booking_food_selections_pkey PRIMARY KEY (id);


--
-- Name: booking_guests booking_guests_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_guests
    ADD CONSTRAINT booking_guests_pkey PRIMARY KEY (id);


--
-- Name: booking_payment_schedule booking_payment_schedule_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_payment_schedule
    ADD CONSTRAINT booking_payment_schedule_pkey PRIMARY KEY (id);


--
-- Name: booking_payment_state_history booking_payment_state_history_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_payment_state_history
    ADD CONSTRAINT booking_payment_state_history_pkey PRIMARY KEY (id);


--
-- Name: booking_price_lines booking_price_lines_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_price_lines
    ADD CONSTRAINT booking_price_lines_pkey PRIMARY KEY (id);


--
-- Name: booking_status_history booking_status_history_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_status_history
    ADD CONSTRAINT booking_status_history_pkey PRIMARY KEY (id);


--
-- Name: booking_terms_acceptance booking_terms_acceptance_booking_id_terms_version_id_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_terms_acceptance
    ADD CONSTRAINT booking_terms_acceptance_booking_id_terms_version_id_key UNIQUE (booking_id, terms_version_id);


--
-- Name: booking_terms_acceptance booking_terms_acceptance_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_terms_acceptance
    ADD CONSTRAINT booking_terms_acceptance_pkey PRIMARY KEY (id);


--
-- Name: bookings bookings_booking_reference_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_booking_reference_key UNIQUE (booking_reference);


--
-- Name: bookings bookings_idempotency_key_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: bookings bookings_inventory_allocation_id_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_inventory_allocation_id_key UNIQUE (inventory_allocation_id);


--
-- Name: bookings bookings_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_pkey PRIMARY KEY (id);


--
-- Name: cancellation_policies cancellation_policies_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.cancellation_policies
    ADD CONSTRAINT cancellation_policies_pkey PRIMARY KEY (id);


--
-- Name: cancellation_policy_tiers cancellation_policy_tiers_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.cancellation_policy_tiers
    ADD CONSTRAINT cancellation_policy_tiers_pkey PRIMARY KEY (id);


--
-- Name: cancellation_policy_tiers cancellation_policy_tiers_policy_id_tier_number_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.cancellation_policy_tiers
    ADD CONSTRAINT cancellation_policy_tiers_policy_id_tier_number_key UNIQUE (policy_id, tier_number);


--
-- Name: chatbot_knowledge_articles chatbot_knowledge_articles_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.chatbot_knowledge_articles
    ADD CONSTRAINT chatbot_knowledge_articles_pkey PRIMARY KEY (id);


--
-- Name: customer_consents customer_consents_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.customer_consents
    ADD CONSTRAINT customer_consents_pkey PRIMARY KEY (id);


--
-- Name: customers customers_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.customers
    ADD CONSTRAINT customers_pkey PRIMARY KEY (id);


--
-- Name: customers customers_resort_id_mobile_e164_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.customers
    ADD CONSTRAINT customers_resort_id_mobile_e164_key UNIQUE (resort_id, mobile_e164);


--
-- Name: data_subject_requests data_subject_requests_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.data_subject_requests
    ADD CONSTRAINT data_subject_requests_pkey PRIMARY KEY (id);


--
-- Name: discount_rules discount_rules_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.discount_rules
    ADD CONSTRAINT discount_rules_pkey PRIMARY KEY (id);


--
-- Name: discount_rules discount_rules_resort_id_code_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.discount_rules
    ADD CONSTRAINT discount_rules_resort_id_code_key UNIQUE (resort_id, code);


--
-- Name: enquiries enquiries_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.enquiries
    ADD CONSTRAINT enquiries_pkey PRIMARY KEY (id);


--
-- Name: enquiry_assignments enquiry_assignments_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.enquiry_assignments
    ADD CONSTRAINT enquiry_assignments_pkey PRIMARY KEY (id);


--
-- Name: resort_configuration excl_config_overlap; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.resort_configuration
    ADD CONSTRAINT excl_config_overlap EXCLUDE USING gist (resort_id WITH =, daterange(effective_from, COALESCE((effective_to + 1), 'infinity'::date), '[)'::text) WITH &&);


--
-- Name: food_meals food_meals_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_meals
    ADD CONSTRAINT food_meals_pkey PRIMARY KEY (id);


--
-- Name: food_meals food_meals_resort_id_meal_type_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_meals
    ADD CONSTRAINT food_meals_resort_id_meal_type_key UNIQUE (resort_id, meal_type);


--
-- Name: food_menu_options food_menu_options_meal_id_option_name_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_menu_options
    ADD CONSTRAINT food_menu_options_meal_id_option_name_key UNIQUE (meal_id, option_name);


--
-- Name: food_menu_options food_menu_options_meal_id_option_number_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_menu_options
    ADD CONSTRAINT food_menu_options_meal_id_option_number_key UNIQUE (meal_id, option_number);


--
-- Name: food_menu_options food_menu_options_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_menu_options
    ADD CONSTRAINT food_menu_options_pkey PRIMARY KEY (id);


--
-- Name: food_pricing_rules food_pricing_rules_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_pricing_rules
    ADD CONSTRAINT food_pricing_rules_pkey PRIMARY KEY (id);


--
-- Name: food_selection_overrides food_selection_overrides_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_selection_overrides
    ADD CONSTRAINT food_selection_overrides_pkey PRIMARY KEY (id);


--
-- Name: guest_charge_rules guest_charge_rules_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.guest_charge_rules
    ADD CONSTRAINT guest_charge_rules_pkey PRIMARY KEY (id);


--
-- Name: inventory_allocations inventory_allocations_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.inventory_allocations
    ADD CONSTRAINT inventory_allocations_pkey PRIMARY KEY (id);


--
-- Name: inventory_allocations inventory_allocations_resort_id_stay_dates_excl; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.inventory_allocations
    ADD CONSTRAINT inventory_allocations_resort_id_stay_dates_excl EXCLUDE USING gist (resort_id WITH =, stay_dates WITH &&) WHERE ((status = ANY (ARRAY['HELD'::resort_app.allocation_status, 'CONFIRMED'::resort_app.allocation_status])));


--
-- Name: invoice_sequences invoice_sequences_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.invoice_sequences
    ADD CONSTRAINT invoice_sequences_pkey PRIMARY KEY (resort_id, financial_year, document_type);


--
-- Name: invoices invoices_document_number_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.invoices
    ADD CONSTRAINT invoices_document_number_key UNIQUE (document_number);


--
-- Name: invoices invoices_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.invoices
    ADD CONSTRAINT invoices_pkey PRIMARY KEY (id);


--
-- Name: notification_templates notification_templates_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.notification_templates
    ADD CONSTRAINT notification_templates_pkey PRIMARY KEY (id);


--
-- Name: notification_templates notification_templates_resort_id_event_code_channel_languag_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.notification_templates
    ADD CONSTRAINT notification_templates_resort_id_event_code_channel_languag_key UNIQUE (resort_id, event_code, channel, language_code);


--
-- Name: notifications notifications_dedupe_key_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.notifications
    ADD CONSTRAINT notifications_dedupe_key_key UNIQUE (dedupe_key);


--
-- Name: notifications notifications_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.notifications
    ADD CONSTRAINT notifications_pkey PRIMARY KEY (id);


--
-- Name: payment_disputes payment_disputes_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_disputes
    ADD CONSTRAINT payment_disputes_pkey PRIMARY KEY (id);


--
-- Name: payment_disputes payment_disputes_provider_dispute_id_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_disputes
    ADD CONSTRAINT payment_disputes_provider_dispute_id_key UNIQUE (provider_dispute_id);


--
-- Name: payment_links payment_links_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_links
    ADD CONSTRAINT payment_links_pkey PRIMARY KEY (id);


--
-- Name: payment_links payment_links_provider_link_id_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_links
    ADD CONSTRAINT payment_links_provider_link_id_key UNIQUE (provider_link_id);


--
-- Name: payment_reconciliation_items payment_reconciliation_items_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_reconciliation_items
    ADD CONSTRAINT payment_reconciliation_items_pkey PRIMARY KEY (id);


--
-- Name: payments payments_idempotency_key_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payments
    ADD CONSTRAINT payments_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: payments payments_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payments
    ADD CONSTRAINT payments_pkey PRIMARY KEY (id);


--
-- Name: payments payments_provider_provider_payment_id_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payments
    ADD CONSTRAINT payments_provider_provider_payment_id_key UNIQUE (provider, provider_payment_id);


--
-- Name: permissions permissions_permission_code_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.permissions
    ADD CONSTRAINT permissions_permission_code_key UNIQUE (permission_code);


--
-- Name: permissions permissions_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.permissions
    ADD CONSTRAINT permissions_pkey PRIMARY KEY (id);


--
-- Name: pricing_rules pricing_rules_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.pricing_rules
    ADD CONSTRAINT pricing_rules_pkey PRIMARY KEY (id);


--
-- Name: refunds refunds_idempotency_key_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.refunds
    ADD CONSTRAINT refunds_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: refunds refunds_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.refunds
    ADD CONSTRAINT refunds_pkey PRIMARY KEY (id);


--
-- Name: refunds refunds_provider_refund_id_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.refunds
    ADD CONSTRAINT refunds_provider_refund_id_key UNIQUE (provider_refund_id);


--
-- Name: resort_configuration resort_configuration_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.resort_configuration
    ADD CONSTRAINT resort_configuration_pkey PRIMARY KEY (id);


--
-- Name: resort_configuration resort_configuration_resort_id_effective_from_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.resort_configuration
    ADD CONSTRAINT resort_configuration_resort_id_effective_from_key UNIQUE (resort_id, effective_from);


--
-- Name: resorts resorts_code_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.resorts
    ADD CONSTRAINT resorts_code_key UNIQUE (code);


--
-- Name: resorts resorts_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.resorts
    ADD CONSTRAINT resorts_pkey PRIMARY KEY (id);


--
-- Name: role_permissions role_permissions_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.role_permissions
    ADD CONSTRAINT role_permissions_pkey PRIMARY KEY (role_id, permission_id);


--
-- Name: roles roles_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.roles
    ADD CONSTRAINT roles_pkey PRIMARY KEY (id);


--
-- Name: roles roles_resort_id_role_code_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.roles
    ADD CONSTRAINT roles_resort_id_role_code_key UNIQUE (resort_id, role_code);


--
-- Name: special_dates special_dates_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.special_dates
    ADD CONSTRAINT special_dates_pkey PRIMARY KEY (id);


--
-- Name: tax_rules tax_rules_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.tax_rules
    ADD CONSTRAINT tax_rules_pkey PRIMARY KEY (id);


--
-- Name: terms_versions terms_versions_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.terms_versions
    ADD CONSTRAINT terms_versions_pkey PRIMARY KEY (id);


--
-- Name: terms_versions terms_versions_resort_id_document_type_version_label_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.terms_versions
    ADD CONSTRAINT terms_versions_resort_id_document_type_version_label_key UNIQUE (resort_id, document_type, version_label);


--
-- Name: user_roles user_roles_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.user_roles
    ADD CONSTRAINT user_roles_pkey PRIMARY KEY (user_id, role_id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: users users_resort_id_identity_provider_subject_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.users
    ADD CONSTRAINT users_resort_id_identity_provider_subject_key UNIQUE (resort_id, identity_provider_subject);


--
-- Name: voice_enquiries voice_enquiries_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.voice_enquiries
    ADD CONSTRAINT voice_enquiries_pkey PRIMARY KEY (enquiry_id);


--
-- Name: whatsapp_conversations whatsapp_conversations_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.whatsapp_conversations
    ADD CONSTRAINT whatsapp_conversations_pkey PRIMARY KEY (id);


--
-- Name: whatsapp_messages whatsapp_messages_pkey; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.whatsapp_messages
    ADD CONSTRAINT whatsapp_messages_pkey PRIMARY KEY (id);


--
-- Name: whatsapp_messages whatsapp_messages_provider_message_id_key; Type: CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.whatsapp_messages
    ADD CONSTRAINT whatsapp_messages_provider_message_id_key UNIQUE (provider_message_id);


--
-- Name: idx_allocations_customer_held; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_allocations_customer_held ON resort_app.inventory_allocations USING btree (customer_id) WHERE (status = 'HELD'::resort_app.allocation_status);


--
-- Name: idx_allocations_expiry; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_allocations_expiry ON resort_app.inventory_allocations USING btree (hold_expires_at) WHERE (status = 'HELD'::resort_app.allocation_status);


--
-- Name: idx_audit_entity; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_audit_entity ON resort_app.audit_logs USING btree (resort_id, entity_name, entity_id, created_at DESC);


--
-- Name: idx_bookings_customer_created; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_bookings_customer_created ON resort_app.bookings USING btree (customer_id, created_at DESC);


--
-- Name: idx_bookings_resort_dates; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_bookings_resort_dates ON resort_app.bookings USING btree (resort_id, check_in, check_out);


--
-- Name: idx_bookings_status; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_bookings_status ON resort_app.bookings USING btree (resort_id, status);


--
-- Name: idx_consents_customer; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_consents_customer ON resort_app.customer_consents USING btree (customer_id, consent_type, recorded_at DESC);


--
-- Name: idx_enquiries_status_created; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_enquiries_status_created ON resort_app.enquiries USING btree (resort_id, enquiry_status, created_at DESC);


--
-- Name: idx_notifications_due; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_notifications_due ON resort_app.notifications USING btree (next_attempt_at) WHERE ((status)::text = 'PENDING'::text);


--
-- Name: idx_pay_state_hist_booking; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_pay_state_hist_booking ON resort_app.booking_payment_state_history USING btree (booking_id, changed_at);


--
-- Name: idx_payment_links_open; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_payment_links_open ON resort_app.payment_links USING btree (expires_at) WHERE ((status)::text = 'CREATED'::text);


--
-- Name: idx_payment_schedule_due; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_payment_schedule_due ON resort_app.booking_payment_schedule USING btree (due_at, status);


--
-- Name: idx_payments_booking_status; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_payments_booking_status ON resort_app.payments USING btree (booking_id, status);


--
-- Name: idx_pricing_rules_asof; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_pricing_rules_asof ON resort_app.pricing_rules USING btree (resort_id, recorded_at, superseded_at);


--
-- Name: idx_pricing_rules_lookup; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_pricing_rules_lookup ON resort_app.pricing_rules USING btree (resort_id, is_active, valid_from, valid_to, priority);


--
-- Name: idx_whatsapp_enquiry_received; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE INDEX idx_whatsapp_enquiry_received ON resort_app.whatsapp_messages USING btree (enquiry_id, received_at);


--
-- Name: uq_schedule_component; Type: INDEX; Schema: resort_app; Owner: -
--

CREATE UNIQUE INDEX uq_schedule_component ON resort_app.booking_payment_schedule USING btree (booking_id, payment_component) WHERE ((payment_component)::text = ANY ((ARRAY['ADVANCE'::character varying, 'BALANCE'::character varying, 'FULL'::character varying])::text[]));


--
-- Name: audit_logs audit_logs_actor_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.audit_logs
    ADD CONSTRAINT audit_logs_actor_user_id_fkey FOREIGN KEY (actor_user_id) REFERENCES resort_app.users(id);


--
-- Name: audit_logs audit_logs_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.audit_logs
    ADD CONSTRAINT audit_logs_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: booking_amendments booking_amendments_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_amendments
    ADD CONSTRAINT booking_amendments_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id);


--
-- Name: booking_amendments booking_amendments_new_allocation_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_amendments
    ADD CONSTRAINT booking_amendments_new_allocation_id_fkey FOREIGN KEY (new_allocation_id) REFERENCES resort_app.inventory_allocations(id);


--
-- Name: booking_amendments booking_amendments_new_cancellation_policy_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_amendments
    ADD CONSTRAINT booking_amendments_new_cancellation_policy_id_fkey FOREIGN KEY (new_cancellation_policy_id) REFERENCES resort_app.cancellation_policies(id);


--
-- Name: booking_amendments booking_amendments_old_allocation_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_amendments
    ADD CONSTRAINT booking_amendments_old_allocation_id_fkey FOREIGN KEY (old_allocation_id) REFERENCES resort_app.inventory_allocations(id);


--
-- Name: booking_amendments booking_amendments_old_cancellation_policy_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_amendments
    ADD CONSTRAINT booking_amendments_old_cancellation_policy_id_fkey FOREIGN KEY (old_cancellation_policy_id) REFERENCES resort_app.cancellation_policies(id);


--
-- Name: booking_amendments booking_amendments_performed_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_amendments
    ADD CONSTRAINT booking_amendments_performed_by_user_id_fkey FOREIGN KEY (performed_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: booking_food_selections booking_food_selections_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_food_selections
    ADD CONSTRAINT booking_food_selections_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id) ON DELETE CASCADE;


--
-- Name: booking_food_selections booking_food_selections_meal_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_food_selections
    ADD CONSTRAINT booking_food_selections_meal_id_fkey FOREIGN KEY (meal_id) REFERENCES resort_app.food_meals(id);


--
-- Name: booking_food_selections booking_food_selections_menu_option_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_food_selections
    ADD CONSTRAINT booking_food_selections_menu_option_id_fkey FOREIGN KEY (menu_option_id) REFERENCES resort_app.food_menu_options(id);


--
-- Name: booking_guests booking_guests_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_guests
    ADD CONSTRAINT booking_guests_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id) ON DELETE CASCADE;


--
-- Name: booking_guests booking_guests_id_verified_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_guests
    ADD CONSTRAINT booking_guests_id_verified_by_user_id_fkey FOREIGN KEY (id_verified_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: booking_payment_schedule booking_payment_schedule_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_payment_schedule
    ADD CONSTRAINT booking_payment_schedule_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id) ON DELETE CASCADE;


--
-- Name: booking_payment_state_history booking_payment_state_history_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_payment_state_history
    ADD CONSTRAINT booking_payment_state_history_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id) ON DELETE CASCADE;


--
-- Name: booking_payment_state_history booking_payment_state_history_changed_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_payment_state_history
    ADD CONSTRAINT booking_payment_state_history_changed_by_user_id_fkey FOREIGN KEY (changed_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: booking_price_lines booking_price_lines_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_price_lines
    ADD CONSTRAINT booking_price_lines_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id) ON DELETE CASCADE;


--
-- Name: booking_price_lines booking_price_lines_source_rule_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_price_lines
    ADD CONSTRAINT booking_price_lines_source_rule_id_fkey FOREIGN KEY (source_rule_id) REFERENCES resort_app.pricing_rules(id);


--
-- Name: booking_status_history booking_status_history_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_status_history
    ADD CONSTRAINT booking_status_history_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id) ON DELETE CASCADE;


--
-- Name: booking_status_history booking_status_history_changed_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_status_history
    ADD CONSTRAINT booking_status_history_changed_by_user_id_fkey FOREIGN KEY (changed_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: booking_terms_acceptance booking_terms_acceptance_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_terms_acceptance
    ADD CONSTRAINT booking_terms_acceptance_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id) ON DELETE CASCADE;


--
-- Name: booking_terms_acceptance booking_terms_acceptance_staff_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_terms_acceptance
    ADD CONSTRAINT booking_terms_acceptance_staff_user_id_fkey FOREIGN KEY (staff_user_id) REFERENCES resort_app.users(id);


--
-- Name: booking_terms_acceptance booking_terms_acceptance_terms_version_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.booking_terms_acceptance
    ADD CONSTRAINT booking_terms_acceptance_terms_version_id_fkey FOREIGN KEY (terms_version_id) REFERENCES resort_app.terms_versions(id);


--
-- Name: bookings bookings_cancellation_policy_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_cancellation_policy_id_fkey FOREIGN KEY (cancellation_policy_id) REFERENCES resort_app.cancellation_policies(id);


--
-- Name: bookings bookings_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: bookings bookings_customer_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES resort_app.customers(id);


--
-- Name: bookings bookings_enquiry_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_enquiry_id_fkey FOREIGN KEY (enquiry_id) REFERENCES resort_app.enquiries(id);


--
-- Name: bookings bookings_inventory_allocation_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_inventory_allocation_id_fkey FOREIGN KEY (inventory_allocation_id) REFERENCES resort_app.inventory_allocations(id);


--
-- Name: bookings bookings_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.bookings
    ADD CONSTRAINT bookings_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: cancellation_policies cancellation_policies_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.cancellation_policies
    ADD CONSTRAINT cancellation_policies_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: cancellation_policy_tiers cancellation_policy_tiers_policy_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.cancellation_policy_tiers
    ADD CONSTRAINT cancellation_policy_tiers_policy_id_fkey FOREIGN KEY (policy_id) REFERENCES resort_app.cancellation_policies(id) ON DELETE CASCADE;


--
-- Name: chatbot_knowledge_articles chatbot_knowledge_articles_approved_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.chatbot_knowledge_articles
    ADD CONSTRAINT chatbot_knowledge_articles_approved_by_user_id_fkey FOREIGN KEY (approved_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: chatbot_knowledge_articles chatbot_knowledge_articles_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.chatbot_knowledge_articles
    ADD CONSTRAINT chatbot_knowledge_articles_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: customer_consents customer_consents_customer_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.customer_consents
    ADD CONSTRAINT customer_consents_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES resort_app.customers(id);


--
-- Name: customer_consents customer_consents_recorded_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.customer_consents
    ADD CONSTRAINT customer_consents_recorded_by_user_id_fkey FOREIGN KEY (recorded_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: customers customers_merged_into_customer_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.customers
    ADD CONSTRAINT customers_merged_into_customer_id_fkey FOREIGN KEY (merged_into_customer_id) REFERENCES resort_app.customers(id);


--
-- Name: customers customers_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.customers
    ADD CONSTRAINT customers_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: data_subject_requests data_subject_requests_customer_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.data_subject_requests
    ADD CONSTRAINT data_subject_requests_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES resort_app.customers(id);


--
-- Name: data_subject_requests data_subject_requests_handled_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.data_subject_requests
    ADD CONSTRAINT data_subject_requests_handled_by_user_id_fkey FOREIGN KEY (handled_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: discount_rules discount_rules_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.discount_rules
    ADD CONSTRAINT discount_rules_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: enquiries enquiries_assigned_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.enquiries
    ADD CONSTRAINT enquiries_assigned_user_id_fkey FOREIGN KEY (assigned_user_id) REFERENCES resort_app.users(id);


--
-- Name: enquiries enquiries_customer_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.enquiries
    ADD CONSTRAINT enquiries_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES resort_app.customers(id);


--
-- Name: enquiries enquiries_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.enquiries
    ADD CONSTRAINT enquiries_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: enquiry_assignments enquiry_assignments_assigned_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.enquiry_assignments
    ADD CONSTRAINT enquiry_assignments_assigned_by_user_id_fkey FOREIGN KEY (assigned_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: enquiry_assignments enquiry_assignments_assigned_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.enquiry_assignments
    ADD CONSTRAINT enquiry_assignments_assigned_user_id_fkey FOREIGN KEY (assigned_user_id) REFERENCES resort_app.users(id);


--
-- Name: enquiry_assignments enquiry_assignments_enquiry_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.enquiry_assignments
    ADD CONSTRAINT enquiry_assignments_enquiry_id_fkey FOREIGN KEY (enquiry_id) REFERENCES resort_app.enquiries(id) ON DELETE CASCADE;


--
-- Name: food_meals food_meals_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_meals
    ADD CONSTRAINT food_meals_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: food_menu_options food_menu_options_meal_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_menu_options
    ADD CONSTRAINT food_menu_options_meal_id_fkey FOREIGN KEY (meal_id) REFERENCES resort_app.food_meals(id) ON DELETE CASCADE;


--
-- Name: food_pricing_rules food_pricing_rules_menu_option_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_pricing_rules
    ADD CONSTRAINT food_pricing_rules_menu_option_id_fkey FOREIGN KEY (menu_option_id) REFERENCES resort_app.food_menu_options(id);


--
-- Name: food_pricing_rules food_pricing_rules_supersedes_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_pricing_rules
    ADD CONSTRAINT food_pricing_rules_supersedes_id_fkey FOREIGN KEY (supersedes_id) REFERENCES resort_app.food_pricing_rules(id);


--
-- Name: food_selection_overrides food_selection_overrides_approved_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_selection_overrides
    ADD CONSTRAINT food_selection_overrides_approved_by_user_id_fkey FOREIGN KEY (approved_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: food_selection_overrides food_selection_overrides_booking_food_selection_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_selection_overrides
    ADD CONSTRAINT food_selection_overrides_booking_food_selection_id_fkey FOREIGN KEY (booking_food_selection_id) REFERENCES resort_app.booking_food_selections(id);


--
-- Name: food_selection_overrides food_selection_overrides_requested_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.food_selection_overrides
    ADD CONSTRAINT food_selection_overrides_requested_by_user_id_fkey FOREIGN KEY (requested_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: guest_charge_rules guest_charge_rules_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.guest_charge_rules
    ADD CONSTRAINT guest_charge_rules_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: guest_charge_rules guest_charge_rules_supersedes_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.guest_charge_rules
    ADD CONSTRAINT guest_charge_rules_supersedes_id_fkey FOREIGN KEY (supersedes_id) REFERENCES resort_app.guest_charge_rules(id);


--
-- Name: inventory_allocations inventory_allocations_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.inventory_allocations
    ADD CONSTRAINT inventory_allocations_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: inventory_allocations inventory_allocations_customer_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.inventory_allocations
    ADD CONSTRAINT inventory_allocations_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES resort_app.customers(id);


--
-- Name: inventory_allocations inventory_allocations_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.inventory_allocations
    ADD CONSTRAINT inventory_allocations_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: invoice_sequences invoice_sequences_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.invoice_sequences
    ADD CONSTRAINT invoice_sequences_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: invoices invoices_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.invoices
    ADD CONSTRAINT invoices_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id);


--
-- Name: invoices invoices_original_invoice_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.invoices
    ADD CONSTRAINT invoices_original_invoice_id_fkey FOREIGN KEY (original_invoice_id) REFERENCES resort_app.invoices(id);


--
-- Name: notification_templates notification_templates_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.notification_templates
    ADD CONSTRAINT notification_templates_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: notifications notifications_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.notifications
    ADD CONSTRAINT notifications_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id);


--
-- Name: notifications notifications_customer_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.notifications
    ADD CONSTRAINT notifications_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES resort_app.customers(id);


--
-- Name: notifications notifications_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.notifications
    ADD CONSTRAINT notifications_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: payment_disputes payment_disputes_payment_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_disputes
    ADD CONSTRAINT payment_disputes_payment_id_fkey FOREIGN KEY (payment_id) REFERENCES resort_app.payments(id);


--
-- Name: payment_links payment_links_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_links
    ADD CONSTRAINT payment_links_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id);


--
-- Name: payment_links payment_links_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_links
    ADD CONSTRAINT payment_links_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: payment_links payment_links_payment_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_links
    ADD CONSTRAINT payment_links_payment_id_fkey FOREIGN KEY (payment_id) REFERENCES resort_app.payments(id);


--
-- Name: payment_reconciliation_items payment_reconciliation_items_payment_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_reconciliation_items
    ADD CONSTRAINT payment_reconciliation_items_payment_id_fkey FOREIGN KEY (payment_id) REFERENCES resort_app.payments(id);


--
-- Name: payment_reconciliation_items payment_reconciliation_items_refund_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_reconciliation_items
    ADD CONSTRAINT payment_reconciliation_items_refund_id_fkey FOREIGN KEY (refund_id) REFERENCES resort_app.refunds(id);


--
-- Name: payment_reconciliation_items payment_reconciliation_items_resolved_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payment_reconciliation_items
    ADD CONSTRAINT payment_reconciliation_items_resolved_by_user_id_fkey FOREIGN KEY (resolved_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: payments payments_booking_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payments
    ADD CONSTRAINT payments_booking_id_fkey FOREIGN KEY (booking_id) REFERENCES resort_app.bookings(id);


--
-- Name: payments payments_recorded_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payments
    ADD CONSTRAINT payments_recorded_by_user_id_fkey FOREIGN KEY (recorded_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: payments payments_verified_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.payments
    ADD CONSTRAINT payments_verified_by_user_id_fkey FOREIGN KEY (verified_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: pricing_rules pricing_rules_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.pricing_rules
    ADD CONSTRAINT pricing_rules_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: pricing_rules pricing_rules_special_date_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.pricing_rules
    ADD CONSTRAINT pricing_rules_special_date_id_fkey FOREIGN KEY (special_date_id) REFERENCES resort_app.special_dates(id);


--
-- Name: pricing_rules pricing_rules_supersedes_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.pricing_rules
    ADD CONSTRAINT pricing_rules_supersedes_id_fkey FOREIGN KEY (supersedes_id) REFERENCES resort_app.pricing_rules(id);


--
-- Name: refunds refunds_approved_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.refunds
    ADD CONSTRAINT refunds_approved_by_user_id_fkey FOREIGN KEY (approved_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: refunds refunds_initiated_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.refunds
    ADD CONSTRAINT refunds_initiated_by_user_id_fkey FOREIGN KEY (initiated_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: refunds refunds_payment_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.refunds
    ADD CONSTRAINT refunds_payment_id_fkey FOREIGN KEY (payment_id) REFERENCES resort_app.payments(id);


--
-- Name: resort_configuration resort_configuration_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.resort_configuration
    ADD CONSTRAINT resort_configuration_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: role_permissions role_permissions_permission_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.role_permissions
    ADD CONSTRAINT role_permissions_permission_id_fkey FOREIGN KEY (permission_id) REFERENCES resort_app.permissions(id) ON DELETE CASCADE;


--
-- Name: role_permissions role_permissions_role_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.role_permissions
    ADD CONSTRAINT role_permissions_role_id_fkey FOREIGN KEY (role_id) REFERENCES resort_app.roles(id) ON DELETE CASCADE;


--
-- Name: roles roles_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.roles
    ADD CONSTRAINT roles_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: special_dates special_dates_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.special_dates
    ADD CONSTRAINT special_dates_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: special_dates special_dates_supersedes_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.special_dates
    ADD CONSTRAINT special_dates_supersedes_id_fkey FOREIGN KEY (supersedes_id) REFERENCES resort_app.special_dates(id);


--
-- Name: tax_rules tax_rules_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.tax_rules
    ADD CONSTRAINT tax_rules_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: terms_versions terms_versions_created_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.terms_versions
    ADD CONSTRAINT terms_versions_created_by_user_id_fkey FOREIGN KEY (created_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: terms_versions terms_versions_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.terms_versions
    ADD CONSTRAINT terms_versions_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: user_roles user_roles_role_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.user_roles
    ADD CONSTRAINT user_roles_role_id_fkey FOREIGN KEY (role_id) REFERENCES resort_app.roles(id) ON DELETE CASCADE;


--
-- Name: user_roles user_roles_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.user_roles
    ADD CONSTRAINT user_roles_user_id_fkey FOREIGN KEY (user_id) REFERENCES resort_app.users(id) ON DELETE CASCADE;


--
-- Name: users users_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.users
    ADD CONSTRAINT users_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: voice_enquiries voice_enquiries_enquiry_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.voice_enquiries
    ADD CONSTRAINT voice_enquiries_enquiry_id_fkey FOREIGN KEY (enquiry_id) REFERENCES resort_app.enquiries(id) ON DELETE CASCADE;


--
-- Name: voice_enquiries voice_enquiries_handled_by_user_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.voice_enquiries
    ADD CONSTRAINT voice_enquiries_handled_by_user_id_fkey FOREIGN KEY (handled_by_user_id) REFERENCES resort_app.users(id);


--
-- Name: whatsapp_conversations whatsapp_conversations_customer_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.whatsapp_conversations
    ADD CONSTRAINT whatsapp_conversations_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES resort_app.customers(id);


--
-- Name: whatsapp_conversations whatsapp_conversations_enquiry_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.whatsapp_conversations
    ADD CONSTRAINT whatsapp_conversations_enquiry_id_fkey FOREIGN KEY (enquiry_id) REFERENCES resort_app.enquiries(id);


--
-- Name: whatsapp_conversations whatsapp_conversations_resort_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.whatsapp_conversations
    ADD CONSTRAINT whatsapp_conversations_resort_id_fkey FOREIGN KEY (resort_id) REFERENCES resort_app.resorts(id);


--
-- Name: whatsapp_messages whatsapp_messages_conversation_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.whatsapp_messages
    ADD CONSTRAINT whatsapp_messages_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES resort_app.whatsapp_conversations(id);


--
-- Name: whatsapp_messages whatsapp_messages_enquiry_id_fkey; Type: FK CONSTRAINT; Schema: resort_app; Owner: -
--

ALTER TABLE ONLY resort_app.whatsapp_messages
    ADD CONSTRAINT whatsapp_messages_enquiry_id_fkey FOREIGN KEY (enquiry_id) REFERENCES resort_app.enquiries(id) ON DELETE CASCADE;


--
-- Name: COLUMN food_pricing_rules.superseded_at; Type: ACL; Schema: resort_app; Owner: -
--

GRANT UPDATE(superseded_at) ON TABLE resort_app.food_pricing_rules TO resort_app_runtime;


--
-- Name: COLUMN guest_charge_rules.superseded_at; Type: ACL; Schema: resort_app; Owner: -
--

GRANT UPDATE(superseded_at) ON TABLE resort_app.guest_charge_rules TO resort_app_runtime;


--
-- Name: COLUMN pricing_rules.superseded_at; Type: ACL; Schema: resort_app; Owner: -
--

GRANT UPDATE(superseded_at) ON TABLE resort_app.pricing_rules TO resort_app_runtime;


--
-- Name: COLUMN special_dates.superseded_at; Type: ACL; Schema: resort_app; Owner: -
--

GRANT UPDATE(superseded_at) ON TABLE resort_app.special_dates TO resort_app_runtime;


--
-- PostgreSQL database dump complete
--


