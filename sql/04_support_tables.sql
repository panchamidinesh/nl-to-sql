
BEGIN;

-- 1. Support coverage: defines what a support contract covers
CREATE TABLE IF NOT EXISTS support_coverage (
    support_coverage_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    support_contract_id UUID NOT NULL
        REFERENCES support_contract(support_contract_id),
    subscription_id UUID NOT NULL
        REFERENCES subscription(subscription_id),
    customisation_id UUID
        REFERENCES customisation(customisation_id),
    subscription_term_id UUID
        REFERENCES subscription_term(subscription_term_id),

    coverage_kind TEXT NOT NULL
        CHECK (coverage_kind IN ('saas', 'customisation')),

    starts_on DATE NOT NULL,
    ends_on DATE NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'expired', 'cancelled')),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CHECK (starts_on < ends_on),

    CHECK (
        (coverage_kind = 'saas'
            AND subscription_term_id IS NOT NULL
            AND customisation_id IS NULL)
        OR
        (coverage_kind = 'customisation'
            AND customisation_id IS NOT NULL
            AND subscription_term_id IS NULL)
    )
);

-- 2. Support tickets: tracks customer issues
CREATE TABLE IF NOT EXISTS support_ticket (
    ticket_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subscription_id UUID NOT NULL
        REFERENCES subscription(subscription_id),
    customisation_id UUID
        REFERENCES customisation(customisation_id),
    support_coverage_id UUID
        REFERENCES support_coverage(support_coverage_id),
    reported_by_contact_id UUID
        REFERENCES contact(contact_id),
    assigned_to_user_id UUID
        REFERENCES app_user(user_id),
    affected_product_version_id UUID
        REFERENCES product_version(product_version_id),

    ticket_number TEXT NOT NULL UNIQUE,
    subject TEXT NOT NULL,
    description TEXT,
    category TEXT NOT NULL,
    severity TEXT NOT NULL
        CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN (
            'new', 'assigned', 'in_progress',
            'waiting_customer', 'waiting_internal',
            'resolved', 'closed', 'cancelled'
        )),

    opened_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    response_due_at TIMESTAMPTZ,
    resolution_due_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ,
    closed_at TIMESTAMPTZ,
    resolution_summary TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CHECK (response_due_at IS NULL OR response_due_at >= opened_at),
    CHECK (resolution_due_at IS NULL OR resolution_due_at >= opened_at),
    CHECK (resolved_at IS NULL OR resolved_at >= opened_at),
    CHECK (closed_at IS NULL OR closed_at >= opened_at),
    CHECK (status <> 'resolved' OR resolved_at IS NOT NULL),
    CHECK (status <> 'closed' OR closed_at IS NOT NULL)
);

-- 3. Ticket events: records ticket activity and status changes
CREATE TABLE IF NOT EXISTS ticket_event (
    ticket_event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL
        REFERENCES support_ticket(ticket_id),
    actor_user_id UUID REFERENCES app_user(user_id),
    actor_contact_id UUID REFERENCES contact(contact_id),

    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    event_type TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT,
    narrative TEXT,
    visibility TEXT NOT NULL DEFAULT 'internal'
        CHECK (visibility IN ('internal', 'customer')),
    escalation_level INTEGER,
    reason TEXT,

    CHECK (
        actor_user_id IS NULL OR actor_contact_id IS NULL
    ),
    CHECK (
        from_status IS NULL OR from_status IN (
            'new', 'assigned', 'in_progress',
            'waiting_customer', 'waiting_internal',
            'resolved', 'closed', 'cancelled'
        )
    ),
    CHECK (
        to_status IS NULL OR to_status IN (
            'new', 'assigned', 'in_progress',
            'waiting_customer', 'waiting_internal',
            'resolved', 'closed', 'cancelled'
        )
    )
);

-- 4. Customer interactions: meetings, calls, emails and other touchpoints
CREATE TABLE IF NOT EXISTS customer_interaction (
    interaction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    contact_id UUID REFERENCES contact(contact_id),
    owner_user_id UUID REFERENCES app_user(user_id),
    ticket_id UUID REFERENCES support_ticket(ticket_id),
    opportunity_id UUID REFERENCES opportunity(opportunity_id),

    interaction_type TEXT NOT NULL,
    subject TEXT NOT NULL,
    notes TEXT,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    follow_up_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes for common joins and lookups
CREATE INDEX IF NOT EXISTS idx_coverage_subscription
    ON support_coverage(subscription_id);

CREATE INDEX IF NOT EXISTS idx_ticket_subscription
    ON support_ticket(subscription_id);

CREATE INDEX IF NOT EXISTS idx_ticket_status_severity
    ON support_ticket(status, severity);

CREATE INDEX IF NOT EXISTS idx_ticket_assignee
    ON support_ticket(assigned_to_user_id);

CREATE INDEX IF NOT EXISTS idx_ticket_event_ticket_time
    ON ticket_event(ticket_id, occurred_at);

CREATE INDEX IF NOT EXISTS idx_interaction_customer_time
    ON customer_interaction(customer_id, occurred_at);

CREATE INDEX IF NOT EXISTS idx_interaction_opportunity
    ON customer_interaction(opportunity_id);

COMMIT;
