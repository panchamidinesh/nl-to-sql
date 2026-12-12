
-- Pathfinder Customer Success Database
-- Stage 1: Foundational tables
-- PostgreSQL 16

BEGIN;

CREATE TABLE IF NOT EXISTS app_user (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    team TEXT,
    role TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    row_version BIGINT NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS customer (
    customer_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_code TEXT NOT NULL UNIQUE,
    account_type TEXT NOT NULL
        CHECK (account_type IN ('enterprise', 'individual')),
    display_name TEXT NOT NULL,
    legal_name TEXT,
    industry TEXT,
    employee_count INTEGER CHECK (employee_count >= 0),
    company_size_band TEXT,
    region TEXT NOT NULL,
    country_code CHAR(2) NOT NULL,
    timezone TEXT NOT NULL,
    website TEXT,
    lifecycle_status TEXT NOT NULL,
    account_owner_id UUID REFERENCES app_user(user_id),
    csm_user_id UUID REFERENCES app_user(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS contact (
    contact_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    full_name TEXT NOT NULL,
    email TEXT,
    phone TEXT,
    job_title TEXT,
    stakeholder_role TEXT NOT NULL,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS product (
    product_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT,
    product_family TEXT NOT NULL,
    lifecycle_status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS product_version (
    product_version_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL REFERENCES product(product_id),
    version_label TEXT NOT NULL,
    released_on DATE NOT NULL,
    end_of_support_on DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1,
    UNIQUE (product_id, version_label)
);

CREATE TABLE IF NOT EXISTS commercial_contract (
    contract_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    contract_number TEXT NOT NULL UNIQUE,
    signed_on DATE,
    starts_on DATE NOT NULL,
    ends_on DATE NOT NULL,
    status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1,
    CHECK (starts_on < ends_on)
);

CREATE TABLE IF NOT EXISTS opportunity_stage (
    stage_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stage_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    sequence_no INTEGER NOT NULL,
    outcome TEXT NOT NULL
        CHECK (outcome IN ('open', 'won', 'lost'))
);

COMMIT;
