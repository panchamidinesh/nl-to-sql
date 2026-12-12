-- Pathfinder Customer Success Database
-- Stage 2: Customer health, goals, subscriptions and opportunities

BEGIN;

-- 1. Customer health assessments
CREATE TABLE IF NOT EXISTS customer_assessment (
    assessment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    assessed_by UUID REFERENCES app_user(user_id),
    assessed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    health_score NUMERIC(5,2)
        CHECK (health_score BETWEEN 0 AND 100),
    satisfaction_score NUMERIC(3,2)
        CHECK (satisfaction_score BETWEEN 1 AND 5),
    churn_risk TEXT NOT NULL
        CHECK (churn_risk IN ('low', 'medium', 'high', 'unknown')),
    rationale TEXT NOT NULL,
    next_review_on DATE,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Customer goals and risks
CREATE TABLE IF NOT EXISTS customer_goal (
    goal_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    owner_user_id UUID REFERENCES app_user(user_id),
    item_type TEXT NOT NULL
        CHECK (item_type IN ('goal', 'risk')),
    description TEXT NOT NULL,
    success_measure TEXT,
    target_date DATE,
    status TEXT NOT NULL,
    progress_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Audit history for database changes
CREATE TABLE IF NOT EXISTS audit_event (
    audit_event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_user_id UUID REFERENCES app_user(user_id),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    table_name TEXT NOT NULL,
    record_id UUID NOT NULL,
    operation TEXT NOT NULL,
    before_values JSONB,
    after_values JSONB,
    reason TEXT
);

-- 4. Customer subscriptions
CREATE TABLE IF NOT EXISTS subscription (
    subscription_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    product_id UUID NOT NULL REFERENCES product(product_id),
    current_version_id UUID REFERENCES product_version(product_version_id),
    subscription_number TEXT NOT NULL UNIQUE,
    environment_name TEXT,
    status TEXT NOT NULL,
    cancelled_effective_on DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1
);

-- 5. Product usage measurements
CREATE TABLE IF NOT EXISTS product_usage_snapshot (
    usage_snapshot_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subscription_id UUID NOT NULL
        REFERENCES subscription(subscription_id),
    period_starts_on DATE NOT NULL,
    period_ends_on DATE NOT NULL,
    active_users INTEGER NOT NULL CHECK (active_users >= 0),
    provisioned_users INTEGER NOT NULL CHECK (provisioned_users >= 0),
    feature_adoption_percent NUMERIC(5,2)
        CHECK (feature_adoption_percent BETWEEN 0 AND 100),
    measured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (period_starts_on <= period_ends_on),
    CHECK (active_users <= provisioned_users),
    UNIQUE (subscription_id, period_starts_on, period_ends_on)
);

-- 6. Customer-specific product customisations
CREATE TABLE IF NOT EXISTS customisation (
    customisation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subscription_id UUID NOT NULL
        REFERENCES subscription(subscription_id),
    owner_user_id UUID REFERENCES app_user(user_id),
    name TEXT NOT NULL,
    description TEXT,
    delivered_on DATE,
    accepted_on DATE,
    status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1
);

-- 7. Support agreements
CREATE TABLE IF NOT EXISTS support_contract (
    support_contract_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    commercial_contract_id UUID
        REFERENCES commercial_contract(contract_id),
    support_contract_number TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    starts_on DATE NOT NULL,
    ends_on DATE NOT NULL,
    support_level TEXT NOT NULL,
    support_hours_description TEXT,
    support_timezone TEXT NOT NULL,
    status TEXT NOT NULL,
    terms_uri TEXT,
    CHECK (starts_on < ends_on),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1
);

-- 8. Sales opportunity stages
-- opportunity_stage was created in Stage 1.

-- 9. Potential customer sales
CREATE TABLE IF NOT EXISTS opportunity (
    opportunity_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customer(customer_id),
    owner_user_id UUID NOT NULL REFERENCES app_user(user_id),
    stage_id UUID NOT NULL REFERENCES opportunity_stage(stage_id),
    primary_contact_id UUID REFERENCES contact(contact_id),
    opportunity_number TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    opportunity_type TEXT NOT NULL
        CHECK (opportunity_type IN
            ('new_sale', 'upsell', 'cross_sell', 'renewal')),
    estimated_value NUMERIC(14,2) NOT NULL
        CHECK (estimated_value >= 0),
    currency_code CHAR(3) NOT NULL,
    expected_close_on DATE NOT NULL,
    next_action TEXT,
    next_action_due_on DATE,
    closed_at TIMESTAMPTZ,
    loss_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by UUID REFERENCES app_user(user_id),
    updated_by UUID REFERENCES app_user(user_id),
    row_version BIGINT NOT NULL DEFAULT 1
);

-- 10. Products proposed in an opportunity
CREATE TABLE IF NOT EXISTS opportunity_product (
    opportunity_product_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    opportunity_id UUID NOT NULL
        REFERENCES opportunity(opportunity_id),
    product_id UUID NOT NULL REFERENCES product(product_id),
    related_subscription_id UUID
        REFERENCES subscription(subscription_id),
    quantity NUMERIC(12,2) NOT NULL CHECK (quantity > 0),
    estimated_line_value NUMERIC(14,2) NOT NULL
        CHECK (estimated_line_value >= 0),
    description TEXT
);

-- 11. Opportunity stage history
CREATE TABLE IF NOT EXISTS opportunity_stage_history (
    stage_history_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    opportunity_id UUID NOT NULL
        REFERENCES opportunity(opportunity_id),
    from_stage_id UUID REFERENCES opportunity_stage(stage_id),
    to_stage_id UUID NOT NULL REFERENCES opportunity_stage(stage_id),
    changed_by UUID NOT NULL REFERENCES app_user(user_id),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reason TEXT
);

COMMIT;