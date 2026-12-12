BEGIN;

-- 1. Repository for signed contract files
CREATE TABLE IF NOT EXISTS document_repository (
    repository_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    repository_type TEXT NOT NULL,
    base_uri TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Exact versions of signed contract documents
CREATE TABLE IF NOT EXISTS contract_document (
    contract_document_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_id UUID NOT NULL
        REFERENCES commercial_contract(contract_id),
    repository_id UUID NOT NULL
        REFERENCES document_repository(repository_id),
    supersedes_document_id UUID
        REFERENCES contract_document(contract_document_id),
    external_document_key TEXT NOT NULL,
    revision_label TEXT NOT NULL,
    document_type TEXT NOT NULL
        CHECK (document_type IN ('agreement', 'order_form', 'amendment')),
    source_uri TEXT NOT NULL,
    checksum TEXT NOT NULL,
    signed_at TIMESTAMPTZ,
    effective_from DATE NOT NULL,
    effective_to DATE,
    ingestion_status TEXT NOT NULL,
    extracted_at TIMESTAMPTZ,
    UNIQUE (repository_id, external_document_key, revision_label),
    CHECK (effective_to IS NULL OR effective_from < effective_to)
);

-- 3. Searchable passages from signed contract files
CREATE TABLE IF NOT EXISTS contract_document_chunk (
    contract_chunk_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_document_id UUID NOT NULL
        REFERENCES contract_document(contract_document_id),
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    clause_reference TEXT,
    page_number INTEGER,
    content_text TEXT NOT NULL,
    search_vector TSVECTOR,
    UNIQUE (contract_document_id, chunk_index)
);

-- 4. Confirmed customer orders
CREATE TABLE IF NOT EXISTS customer_order (
    order_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    opportunity_id UUID NOT NULL UNIQUE
        REFERENCES opportunity(opportunity_id),
    won_stage_history_id UUID NOT NULL UNIQUE
        REFERENCES opportunity_stage_history(stage_history_id),
    contract_id UUID NOT NULL
        REFERENCES commercial_contract(contract_id),
    contract_document_id UUID NOT NULL
        REFERENCES contract_document(contract_document_id),
    supersedes_order_id UUID REFERENCES customer_order(order_id),
    order_number TEXT NOT NULL UNIQUE,
    customer_po_number TEXT,
    confirmed_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('confirmed', 'in_fulfilment', 'fulfilled', 'cancelled')),
    currency_code CHAR(3) NOT NULL,
    fulfilled_at TIMESTAMPTZ,
    cancelled_at TIMESTAMPTZ,
    cancellation_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (status <> 'fulfilled' OR fulfilled_at IS NOT NULL),
    CHECK (status <> 'cancelled' OR cancelled_at IS NOT NULL)
);

-- 5. Items and charges included in each order
CREATE TABLE IF NOT EXISTS customer_order_line (
    order_line_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id UUID NOT NULL REFERENCES customer_order(order_id),
    opportunity_product_id UUID
        REFERENCES opportunity_product(opportunity_product_id),
    product_id UUID NOT NULL REFERENCES product(product_id),
    related_subscription_id UUID REFERENCES subscription(subscription_id),
    line_number INTEGER NOT NULL CHECK (line_number > 0),
    description TEXT NOT NULL,
    charge_type TEXT NOT NULL
        CHECK (charge_type IN ('recurring', 'one_time')),
    quantity NUMERIC(12,2) NOT NULL CHECK (quantity > 0),
    quantity_unit TEXT NOT NULL,
    unit_price NUMERIC(14,2) NOT NULL CHECK (unit_price >= 0),
    billing_period_months INTEGER,
    billing_period_count INTEGER NOT NULL DEFAULT 1
        CHECK (billing_period_count > 0),
    service_starts_on DATE NOT NULL,
    service_ends_on DATE NOT NULL,
    UNIQUE (order_id, line_number),
    CHECK (service_starts_on < service_ends_on),
    CHECK (
        (charge_type = 'recurring' AND billing_period_months > 0)
        OR charge_type = 'one_time'
    )
);

-- 6. Verified discounts for order lines
CREATE TABLE IF NOT EXISTS order_line_discount (
    order_line_discount_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    order_line_id UUID NOT NULL UNIQUE
        REFERENCES customer_order_line(order_line_id),
    source_chunk_id UUID NOT NULL
        REFERENCES contract_document_chunk(contract_chunk_id),
    verified_by UUID NOT NULL REFERENCES app_user(user_id),
    discount_type TEXT NOT NULL
        CHECK (discount_type IN ('percentage', 'fixed_amount')),
    discount_percent NUMERIC(5,2)
        CHECK (discount_percent BETWEEN 0 AND 100),
    discount_amount_per_period NUMERIC(14,2)
        CHECK (discount_amount_per_period >= 0),
    description TEXT NOT NULL,
    condition_text TEXT,
    verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        (discount_type = 'percentage'
            AND discount_percent IS NOT NULL
            AND discount_amount_per_period IS NULL)
        OR
        (discount_type = 'fixed_amount'
            AND discount_amount_per_period IS NOT NULL
            AND discount_percent IS NULL)
    )
);

-- 7. Commercial terms over time for each subscription
CREATE TABLE IF NOT EXISTS subscription_term (
    subscription_term_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subscription_id UUID NOT NULL
        REFERENCES subscription(subscription_id),
    contract_id UUID NOT NULL
        REFERENCES commercial_contract(contract_id),
    order_line_id UUID NOT NULL
        REFERENCES customer_order_line(order_line_id),
    previous_term_id UUID UNIQUE
        REFERENCES subscription_term(subscription_term_id),
    starts_on DATE NOT NULL,
    ends_on DATE NOT NULL,
    quantity NUMERIC(12,2) NOT NULL CHECK (quantity > 0),
    quantity_unit TEXT NOT NULL,
    unit_price NUMERIC(14,2) NOT NULL CHECK (unit_price >= 0),
    billing_period_months INTEGER NOT NULL
        CHECK (billing_period_months > 0),
    currency_code CHAR(3) NOT NULL,
    discount_percent NUMERIC(5,2) NOT NULL DEFAULT 0
        CHECK (discount_percent BETWEEN 0 AND 100),
    discount_amount NUMERIC(14,2) NOT NULL DEFAULT 0
        CHECK (discount_amount >= 0),
    auto_renew BOOLEAN NOT NULL DEFAULT FALSE,
    renewal_notice_days INTEGER NOT NULL DEFAULT 0
        CHECK (renewal_notice_days >= 0),
    renewal_due_on DATE NOT NULL,
    status TEXT NOT NULL,
    change_reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (starts_on < ends_on),
    CHECK (discount_percent = 0 OR discount_amount = 0)
);

-- Useful indexes for common joins and date-based lookups
CREATE INDEX IF NOT EXISTS idx_order_line_order
    ON customer_order_line(order_id);

CREATE INDEX IF NOT EXISTS idx_term_subscription_dates
    ON subscription_term(subscription_id, starts_on, ends_on);

CREATE INDEX IF NOT EXISTS idx_term_renewal_due
    ON subscription_term(renewal_due_on);

CREATE INDEX IF NOT EXISTS idx_contract_chunk_document
    ON contract_document_chunk(contract_document_id);

COMMIT;