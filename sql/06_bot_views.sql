
BEGIN;

-- 1. Customer profile with the latest assessment
CREATE OR REPLACE VIEW v_customer_profile AS
SELECT
    c.customer_id,
    c.customer_code,
    c.display_name AS customer_name,
    c.account_type,
    c.industry,
    c.region,
    c.country_code,
    c.lifecycle_status,
    owner_user.display_name AS account_owner,
    csm_user.display_name AS customer_success_manager,
    assessment.health_score,
    assessment.satisfaction_score,
    assessment.churn_risk,
    assessment.assessed_at AS last_assessed_at
FROM customer c
LEFT JOIN app_user owner_user
    ON owner_user.user_id = c.account_owner_id
LEFT JOIN app_user csm_user
    ON csm_user.user_id = c.csm_user_id
LEFT JOIN LATERAL (
    SELECT
        ca.health_score,
        ca.satisfaction_score,
        ca.churn_risk,
        ca.assessed_at
    FROM customer_assessment ca
    WHERE ca.customer_id = c.customer_id
    ORDER BY ca.assessed_at DESC, ca.assessment_id DESC
    LIMIT 1
) assessment ON TRUE;


-- 2. Currently effective subscription terms
CREATE OR REPLACE VIEW v_current_subscriptions AS
SELECT
    s.subscription_id,
    s.subscription_number,
    s.customer_id,
    c.display_name AS customer_name,
    p.product_id,
    p.name AS product_name,
    pv.version_label AS current_product_version,
    st.subscription_term_id,
    st.starts_on,
    st.ends_on,
    st.quantity,
    st.quantity_unit,
    st.unit_price,
    st.billing_period_months,
    st.currency_code,
    st.renewal_due_on,
    st.auto_renew
FROM subscription s
JOIN customer c
    ON c.customer_id = s.customer_id
JOIN product p
    ON p.product_id = s.product_id
JOIN subscription_term st
    ON st.subscription_id = s.subscription_id
LEFT JOIN product_version pv
    ON pv.product_version_id = s.current_version_id
WHERE s.status IN ('active', 'cancellation_scheduled')
  AND (
      s.cancelled_effective_on IS NULL
      OR CURRENT_DATE < s.cancelled_effective_on
  )
  AND st.status = 'active'
  AND st.starts_on <= CURRENT_DATE
  AND CURRENT_DATE < st.ends_on;


-- 3. Active support issues with overdue indicators
CREATE OR REPLACE VIEW v_active_issues AS
SELECT
    t.ticket_id,
    t.ticket_number,
    s.customer_id,
    c.display_name AS customer_name,
    p.name AS product_name,
    t.subject,
    t.category,
    t.severity,
    t.status,
    t.opened_at,
    t.response_due_at,
    t.resolution_due_at,
    u.display_name AS assigned_agent,
    (
        t.response_due_at < NOW()
    ) AS response_overdue,
    (
        t.resolution_due_at < NOW()
    ) AS resolution_overdue
FROM support_ticket t
JOIN subscription s
    ON s.subscription_id = t.subscription_id
JOIN customer c
    ON c.customer_id = s.customer_id
JOIN product p
    ON p.product_id = s.product_id
LEFT JOIN app_user u
    ON u.user_id = t.assigned_to_user_id
WHERE t.status IN (
    'new', 'assigned', 'in_progress',
    'waiting_customer', 'waiting_internal'
);


-- 4. Open sales opportunities
CREATE OR REPLACE VIEW v_open_opportunities AS
SELECT
    o.opportunity_id,
    o.opportunity_number,
    o.customer_id,
    c.display_name AS customer_name,
    o.name AS opportunity_name,
    o.opportunity_type,
    stage.name AS current_stage,
    owner_user.display_name AS opportunity_owner,
    o.estimated_value,
    o.currency_code,
    o.expected_close_on,
    o.next_action,
    o.next_action_due_on
FROM opportunity o
JOIN customer c
    ON c.customer_id = o.customer_id
JOIN opportunity_stage stage
    ON stage.stage_id = o.stage_id
JOIN app_user owner_user
    ON owner_user.user_id = o.owner_user_id
WHERE stage.outcome = 'open';


-- 5. Eligible product-document revisions and scopes
CREATE OR REPLACE VIEW v_approved_product_documents AS
SELECT
    d.document_id,
    d.title,
    d.document_type,
    d.audience,
    dv.document_version_id,
    dv.revision_label,
    dv.source_uri,
    dv.review_due_at,
    scope.product_id,
    p.name AS product_name,
    scope.product_version_id,
    pv.version_label AS scoped_product_version,
    scope.applicability_notes
FROM knowledge_document d
JOIN document_version dv
    ON dv.document_id = d.document_id
JOIN document_product_scope scope
    ON scope.document_version_id = dv.document_version_id
JOIN product p
    ON p.product_id = scope.product_id
LEFT JOIN product_version pv
    ON pv.product_version_id = scope.product_version_id
WHERE d.is_archived = FALSE
  AND dv.is_current = TRUE
  AND dv.approval_status = 'approved'
  AND dv.ingestion_status = 'indexed'
  AND (
      dv.review_due_at IS NULL
      OR dv.review_due_at >= CURRENT_DATE
  );


-- Helpful indexes for common customer and sales queries
CREATE INDEX IF NOT EXISTS idx_customer_code
    ON customer(customer_code);

CREATE INDEX IF NOT EXISTS idx_contact_customer
    ON contact(customer_id);

CREATE INDEX IF NOT EXISTS idx_subscription_customer_product
    ON subscription(customer_id, product_id);

CREATE INDEX IF NOT EXISTS idx_opportunity_customer_stage
    ON opportunity(customer_id, stage_id);

COMMIT;
