
BEGIN;

-- =========================================================
-- 1. APPLICATION USERS
-- =========================================================

INSERT INTO app_user
    (user_id, display_name, email, team, role, is_active)
VALUES
    ('10000000-0000-0000-0000-000000000001',
     'Aarav Sharma', 'aarav.sharma.demo@example.com',
     'Customer Success', 'CSM', TRUE),

    ('10000000-0000-0000-0000-000000000002',
     'Diya Nair', 'diya.nair.demo@example.com',
     'Sales', 'Account Executive', TRUE),

    ('10000000-0000-0000-0000-000000000003',
     'Rohan Mehta', 'rohan.mehta.demo@example.com',
     'Support', 'Support Engineer', TRUE)
ON CONFLICT DO NOTHING;


-- =========================================================
-- 2. CUSTOMERS
-- =========================================================

INSERT INTO customer
    (customer_id, customer_code, account_type, display_name,
     legal_name, industry, employee_count, company_size_band,
     region, country_code, timezone, website, lifecycle_status,
     account_owner_id, csm_user_id)
VALUES
    ('20000000-0000-0000-0000-000000000001',
     'CUST-DEMO-001', 'enterprise', 'Acme Technologies',
     'Acme Technologies Private Limited', 'Technology',
     1200, 'enterprise', 'APAC', 'IN', 'Asia/Kolkata',
     'https://example.com/acme', 'active',
     '10000000-0000-0000-0000-000000000002',
     '10000000-0000-0000-0000-000000000001'),

    ('20000000-0000-0000-0000-000000000002',
     'CUST-DEMO-002', 'enterprise', 'BluePeak Analytics',
     'BluePeak Analytics Private Limited', 'Analytics',
     450, 'mid_market', 'APAC', 'IN', 'Asia/Kolkata',
     'https://example.com/bluepeak', 'active',
     '10000000-0000-0000-0000-000000000002',
     '10000000-0000-0000-0000-000000000001'),

    ('20000000-0000-0000-0000-000000000003',
     'CUST-DEMO-003', 'enterprise', 'Northstar Retail',
     'Northstar Retail Limited', 'Retail',
     280, 'mid_market', 'EMEA', 'GB', 'Europe/London',
     'https://example.com/northstar', 'active',
     '10000000-0000-0000-0000-000000000002',
     '10000000-0000-0000-0000-000000000001')
ON CONFLICT DO NOTHING;


-- =========================================================
-- 3. CUSTOMER CONTACTS
-- =========================================================

INSERT INTO contact
    (contact_id, customer_id, full_name, email, job_title,
     stakeholder_role, is_primary, is_active)
VALUES
    ('30000000-0000-0000-0000-000000000001',
     '20000000-0000-0000-0000-000000000001',
     'Ananya Rao', 'ananya.rao.demo@example.com',
     'Head of Operations', 'decision_maker', TRUE, TRUE),

    ('30000000-0000-0000-0000-000000000002',
     '20000000-0000-0000-0000-000000000001',
     'Vikram Shah', 'vikram.shah.demo@example.com',
     'IT Manager', 'technical', FALSE, TRUE),

    ('30000000-0000-0000-0000-000000000003',
     '20000000-0000-0000-0000-000000000002',
     'Meera Iyer', 'meera.iyer.demo@example.com',
     'Customer Success Lead', 'champion', TRUE, TRUE),

    ('30000000-0000-0000-0000-000000000004',
     '20000000-0000-0000-0000-000000000003',
     'Oliver James', 'oliver.james.demo@example.com',
     'IT Director', 'decision_maker', TRUE, TRUE)
ON CONFLICT DO NOTHING;


-- =========================================================
-- 4. PRODUCTS
-- =========================================================

INSERT INTO product
    (product_id, product_code, name, description,
     product_family, lifecycle_status)
VALUES
    ('40000000-0000-0000-0000-000000000001',
     'ANALYTICS-PRO', 'Analytics Pro',
     'Advanced business analytics and reporting platform.',
     'Analytics', 'active'),

    ('40000000-0000-0000-0000-000000000002',
     'AUTOMATION-ENT', 'Automation Enterprise',
     'Workflow automation and enterprise integration platform.',
     'Automation', 'active'),

    ('40000000-0000-0000-0000-000000000003',
     'SUPPORT-PLUS', 'Support Plus',
     'Enhanced support and service management offering.',
     'Support', 'active')
ON CONFLICT DO NOTHING;


-- =========================================================
-- 5. PRODUCT VERSIONS
-- =========================================================

INSERT INTO product_version
    (product_version_id, product_id, version_label, released_on,
     end_of_support_on)
VALUES
    ('50000000-0000-0000-0000-000000000001',
     '40000000-0000-0000-0000-000000000001',
     '3.2', '2026-01-15', '2028-01-15'),

    ('50000000-0000-0000-0000-000000000002',
     '40000000-0000-0000-0000-000000000001',
     '3.1', '2025-06-01', '2027-06-01'),

    ('50000000-0000-0000-0000-000000000003',
     '40000000-0000-0000-0000-000000000002',
     '2.5', '2026-02-01', '2028-02-01'),

    ('50000000-0000-0000-0000-000000000004',
     '40000000-0000-0000-0000-000000000003',
     '1.4', '2025-11-01', '2027-11-01')
ON CONFLICT DO NOTHING;


-- =========================================================
-- 6. CUSTOMER HEALTH ASSESSMENTS
-- =========================================================

INSERT INTO customer_assessment
    (assessment_id, customer_id, assessed_by, assessed_at,
     health_score, satisfaction_score, churn_risk, rationale,
     next_review_on)
VALUES
    ('60000000-0000-0000-0000-000000000001',
     '20000000-0000-0000-0000-000000000001',
     '10000000-0000-0000-0000-000000000001',
     CURRENT_TIMESTAMP - INTERVAL '5 days',
     88, 5, 'low',
     'Strong product adoption and positive stakeholder feedback.',
     CURRENT_DATE + 30),

    ('60000000-0000-0000-0000-000000000002',
     '20000000-0000-0000-0000-000000000002',
     '10000000-0000-0000-0000-000000000001',
     CURRENT_TIMESTAMP - INTERVAL '2 days',
     61, 3, 'medium',
     'Adoption is moderate and additional training is required.',
     CURRENT_DATE + 14),

    ('60000000-0000-0000-0000-000000000003',
     '20000000-0000-0000-0000-000000000003',
     '10000000-0000-0000-0000-000000000001',
     CURRENT_TIMESTAMP - INTERVAL '1 day',
     38, 2, 'high',
     'Low engagement and unresolved support concerns.',
     CURRENT_DATE + 7)
ON CONFLICT DO NOTHING;


-- =========================================================
-- 7. CUSTOMER GOALS AND RISKS
-- =========================================================

INSERT INTO customer_goal
    (goal_id, customer_id, owner_user_id, item_type,
     description, success_measure, target_date, status, progress_note)
VALUES
    ('70000000-0000-0000-0000-000000000001',
     '20000000-0000-0000-0000-000000000001',
     '10000000-0000-0000-0000-000000000001',
     'goal', 'Expand analytics adoption',
     'Reach 80% active-user adoption',
     CURRENT_DATE + 60, 'in_progress',
     'Adoption is progressing well.'),

    ('70000000-0000-0000-0000-000000000002',
     '20000000-0000-0000-0000-000000000002',
     '10000000-0000-0000-0000-000000000001',
     'goal', 'Complete user training',
     'Train all department leads',
     CURRENT_DATE + 30, 'in_progress',
     'Training sessions are being scheduled.'),

    ('70000000-0000-0000-0000-000000000003',
     '20000000-0000-0000-0000-000000000003',
     '10000000-0000-0000-0000-000000000001',
     'risk', 'Low product engagement',
     'Increase monthly active users',
     CURRENT_DATE + 21, 'open',
     'A recovery plan is needed.')
ON CONFLICT DO NOTHING;


-- =========================================================
-- 8. OPPORTUNITY PIPELINE STAGES
-- =========================================================

INSERT INTO opportunity_stage
    (stage_id, stage_code, name, sequence_no, outcome)
VALUES
    ('80000000-0000-0000-0000-000000000001',
     'QUALIFICATION', 'Qualification', 1, 'open'),

    ('80000000-0000-0000-0000-000000000002',
     'PROPOSAL', 'Proposal', 2, 'open'),

    ('80000000-0000-0000-0000-000000000003',
     'NEGOTIATION', 'Negotiation', 3, 'open'),

    ('80000000-0000-0000-0000-000000000004',
     'CLOSED_WON', 'Closed Won', 4, 'won'),

    ('80000000-0000-0000-0000-000000000005',
     'CLOSED_LOST', 'Closed Lost', 5, 'lost')
ON CONFLICT DO NOTHING;

COMMIT;


-- =========================================================
-- 9. COMMERCIAL CONTRACTS
-- =========================================================

BEGIN;

INSERT INTO commercial_contract
    (contract_id, customer_id, contract_number,
     signed_on, starts_on, ends_on, status)
VALUES
    ('90000000-0000-0000-0000-000000000001',
     '20000000-0000-0000-0000-000000000001',
     'CON-DEMO-001',
     CURRENT_DATE - 30,
     CURRENT_DATE - 30,
     CURRENT_DATE + 335,
     'active'),

    ('90000000-0000-0000-0000-000000000002',
     '20000000-0000-0000-0000-000000000002',
     'CON-DEMO-002',
     CURRENT_DATE - 15,
     CURRENT_DATE - 15,
     CURRENT_DATE + 350,
     'active'),

    ('90000000-0000-0000-0000-000000000003',
     '20000000-0000-0000-0000-000000000003',
     'CON-DEMO-003',
     CURRENT_DATE - 60,
     CURRENT_DATE - 60,
     CURRENT_DATE + 305,
     'active')
ON CONFLICT DO NOTHING;

COMMIT;


-- =========================================================
-- 10. SALES OPPORTUNITIES
-- =========================================================

BEGIN;

INSERT INTO opportunity
    (opportunity_id, customer_id, owner_user_id, stage_id,
     primary_contact_id, opportunity_number, name,
     opportunity_type, estimated_value, currency_code,
     expected_close_on, next_action, next_action_due_on,
     closed_at, loss_reason)
VALUES
    ('a3000000-0000-0000-0000-000000000001',
     '20000000-0000-0000-0000-000000000001',
     '10000000-0000-0000-0000-000000000002',
     '80000000-0000-0000-0000-000000000004',
     '30000000-0000-0000-0000-000000000001',
     'OPP-DEMO-001',
     'Acme Analytics Expansion',
     'upsell', 50000, 'USD',
     CURRENT_DATE - 5,
     'Plan customer onboarding',
     CURRENT_DATE + 7,
     CURRENT_TIMESTAMP, NULL),

    ('a3000000-0000-0000-0000-000000000002',
     '20000000-0000-0000-0000-000000000002',
     '10000000-0000-0000-0000-000000000002',
     '80000000-0000-0000-0000-000000000002',
     '30000000-0000-0000-0000-000000000003',
     'OPP-DEMO-002',
     'BluePeak Automation Proposal',
     'new_sale', 32000, 'USD',
     CURRENT_DATE + 20,
     'Send revised proposal',
     CURRENT_DATE + 5,
     NULL, NULL),

    ('a3000000-0000-0000-0000-000000000003',
     '20000000-0000-0000-0000-000000000003',
     '10000000-0000-0000-0000-000000000002',
     '80000000-0000-0000-0000-000000000003',
     '30000000-0000-0000-0000-000000000004',
     'OPP-DEMO-003',
     'Northstar Renewal Discussion',
     'renewal', 18000, 'GBP',
     CURRENT_DATE + 45,
     'Arrange renewal meeting',
     CURRENT_DATE + 10,
     NULL, NULL)
ON CONFLICT DO NOTHING;

COMMIT;




-- =========================================================
-- 11. PRODUCTS ASSOCIATED WITH OPPORTUNITIES
-- =========================================================

BEGIN;

INSERT INTO opportunity_product
    (opportunity_product_id, opportunity_id, product_id,
     related_subscription_id, quantity, estimated_line_value,
     description)
VALUES
    ('b4000000-0000-0000-0000-000000000001',
     'a3000000-0000-0000-0000-000000000001',
     '40000000-0000-0000-0000-000000000001',
     NULL, 100, 50000,
     'Analytics Pro expansion'),

    ('b4000000-0000-0000-0000-000000000002',
     'a3000000-0000-0000-0000-000000000002',
     '40000000-0000-0000-0000-000000000002',
     NULL, 50, 32000,
     'Automation Enterprise deployment'),

    ('b4000000-0000-0000-0000-000000000003',
     'a3000000-0000-0000-0000-000000000003',
     '40000000-0000-0000-0000-000000000001',
     NULL, 40, 18000,
     'Analytics Pro renewal')
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 12. OPPORTUNITY STAGE HISTORY
-- =========================================================

BEGIN;

INSERT INTO opportunity_stage_history
    (stage_history_id, opportunity_id, from_stage_id, to_stage_id,
     changed_by, changed_at, reason)
VALUES
    (
        'c5000000-0000-0000-0000-000000000001',
        'a3000000-0000-0000-0000-000000000001',
        '80000000-0000-0000-0000-000000000003',
        '80000000-0000-0000-0000-000000000004',
        '10000000-0000-0000-0000-000000000002',
        CURRENT_TIMESTAMP - INTERVAL '5 days',
        'Opportunity successfully won'
    ),
    (
        'c5000000-0000-0000-0000-000000000002',
        'a3000000-0000-0000-0000-000000000002',
        '80000000-0000-0000-0000-000000000001',
        '80000000-0000-0000-0000-000000000002',
        '10000000-0000-0000-0000-000000000002',
        CURRENT_TIMESTAMP - INTERVAL '2 days',
        'Proposal prepared for customer'
    ),
    (
        'c5000000-0000-0000-0000-000000000003',
        'a3000000-0000-0000-0000-000000000003',
        '80000000-0000-0000-0000-000000000002',
        '80000000-0000-0000-0000-000000000003',
        '10000000-0000-0000-0000-000000000002',
        CURRENT_TIMESTAMP - INTERVAL '1 day',
        'Renewal moved into negotiation'
    )
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 13. CONTRACT DOCUMENT REPOSITORY
-- =========================================================

BEGIN;

INSERT INTO document_repository
    (repository_id, name, repository_type, base_uri)
VALUES
    (
        '91000000-0000-0000-0000-000000000001',
        'Demo Contract Repository',
        'database',
        'https://example.com/demo-contracts'
    )
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 14. CONTRACT DOCUMENTS
-- =========================================================

BEGIN;

INSERT INTO contract_document
    (contract_document_id, contract_id, repository_id,
     external_document_key, revision_label, document_type,
     source_uri, checksum, signed_at, effective_from,
     effective_to, ingestion_status, extracted_at)
VALUES
    (
        '92000000-0000-0000-0000-000000000001',
        '90000000-0000-0000-0000-000000000001',
        '91000000-0000-0000-0000-000000000001',
        'CON-DEMO-001-DOC',
        'v1',
        'agreement',
        'https://example.com/contracts/CON-DEMO-001',
        'demo-checksum-acme-v1',
        CURRENT_TIMESTAMP - INTERVAL '30 days',
        CURRENT_DATE - 30,
        CURRENT_DATE + 335,
        'indexed',
        CURRENT_TIMESTAMP
    )
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 15. CUSTOMER ORDER
-- =========================================================

BEGIN;

INSERT INTO customer_order
    (order_id, customer_id, opportunity_id,
     won_stage_history_id, contract_id, contract_document_id,
     order_number, customer_po_number, confirmed_at,
     status, currency_code, created_at)
VALUES
    (
        '96000000-0000-0000-0000-000000000001',
        '20000000-0000-0000-0000-000000000001',
        'a3000000-0000-0000-0000-000000000001',
        'c5000000-0000-0000-0000-000000000001',
        '90000000-0000-0000-0000-000000000001',
        '92000000-0000-0000-0000-000000000001',
        'ORD-DEMO-001',
        'PO-ACME-001',
        CURRENT_TIMESTAMP - INTERVAL '5 days',
        'confirmed',
        'USD',
        CURRENT_TIMESTAMP - INTERVAL '5 days'
    )
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 16. CUSTOMER ORDER LINE
-- =========================================================

BEGIN;

INSERT INTO customer_order_line
    (order_line_id, order_id, opportunity_product_id,
     product_id, related_subscription_id, line_number,
     description, charge_type, quantity, quantity_unit,
     unit_price, billing_period_months, billing_period_count,
     service_starts_on, service_ends_on)
VALUES
    (
        'd6000000-0000-0000-0000-000000000001',
        '96000000-0000-0000-0000-000000000001',
        'b4000000-0000-0000-0000-000000000001',
        '40000000-0000-0000-0000-000000000001',
        NULL,
        1,
        'Analytics Pro annual subscription for Acme',
        'recurring',
        100,
        'user',
        500,
        12,
        1,
        CURRENT_DATE - 5,
        CURRENT_DATE + 360
    )
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 17. CUSTOMER SUBSCRIPTION
-- =========================================================

BEGIN;

INSERT INTO subscription
    (subscription_id, customer_id, product_id,
     current_version_id, subscription_number,
     environment_name, status, created_at)
VALUES
    (
        'e7000000-0000-0000-0000-000000000001',
        '20000000-0000-0000-0000-000000000001',
        '40000000-0000-0000-0000-000000000001',
        '50000000-0000-0000-0000-000000000001',
        'SUB-DEMO-001',
        'Production',
        'active',
        CURRENT_TIMESTAMP - INTERVAL '5 days'
    )
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 18. SUBSCRIPTION TERM
-- =========================================================

BEGIN;

INSERT INTO subscription_term
    (subscription_term_id, subscription_id, contract_id,
     order_line_id, previous_term_id, starts_on, ends_on,
     quantity, quantity_unit, unit_price, billing_period_months,
     currency_code, discount_percent, discount_amount,
     auto_renew, renewal_notice_days, renewal_due_on,
     status, change_reason)
VALUES
    (
        'f8000000-0000-0000-0000-000000000001',
        'e7000000-0000-0000-0000-000000000001',
        '90000000-0000-0000-0000-000000000001',
        'd6000000-0000-0000-0000-000000000001',
        NULL,
        CURRENT_DATE - 5,
        CURRENT_DATE + 360,
        100,
        'user',
        500,
        12,
        'USD',
        0,
        0,
        TRUE,
        30,
        CURRENT_DATE + 330,
        'active',
        'Initial subscription term'
    )
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 19. SUPPORT CONTRACT AND COVERAGE
-- =========================================================

BEGIN;

INSERT INTO support_contract
    (support_contract_id, customer_id, commercial_contract_id,
     support_contract_number, name, starts_on, ends_on,
     support_level, support_hours_description,
     support_timezone, status, terms_uri)
VALUES
    (
        'a9000000-0000-0000-0000-000000000001',
        '20000000-0000-0000-0000-000000000001',
        '90000000-0000-0000-0000-000000000001',
        'SUP-DEMO-001',
        'Acme Premium Support',
        CURRENT_DATE - 5,
        CURRENT_DATE + 360,
        'premium',
        '24x7 support for critical issues',
        'Asia/Kolkata',
        'active',
        'https://example.com/support/SUP-DEMO-001'
    )
ON CONFLICT DO NOTHING;

INSERT INTO support_coverage
    (support_coverage_id, support_contract_id, subscription_id,
     customisation_id, subscription_term_id, coverage_kind,
     starts_on, ends_on, status)
VALUES
    (
        'aa000000-0000-0000-0000-000000000001',
        'a9000000-0000-0000-0000-000000000001',
        'e7000000-0000-0000-0000-000000000001',
        NULL,
        'f8000000-0000-0000-0000-000000000001',
        'saas',
        CURRENT_DATE - 5,
        CURRENT_DATE + 360,
        'active'
    )
ON CONFLICT DO NOTHING;

COMMIT;



-- =========================================================
-- 20. SUPPORT TICKET, TICKET EVENT AND CUSTOMER INTERACTION
-- =========================================================

BEGIN;

-- Support ticket
INSERT INTO support_ticket
    (ticket_id, subscription_id, support_coverage_id,
     reported_by_contact_id, assigned_to_user_id,
     affected_product_version_id, ticket_number,
     subject, description, category, severity, status, opened_at)
VALUES
    (
        'ab000000-0000-0000-0000-000000000001',
        'e7000000-0000-0000-0000-000000000001',
        'aa000000-0000-0000-0000-000000000001',
        '30000000-0000-0000-0000-000000000001',
        '10000000-0000-0000-0000-000000000003',
        '50000000-0000-0000-0000-000000000001',
        'TKT-DEMO-001',
        'Analytics dashboard loading slowly',
        'Customer reports slow dashboard loading during peak usage.',
        'technical',
        'high',
        'in_progress',
        CURRENT_TIMESTAMP - INTERVAL '2 days'
    )
ON CONFLICT DO NOTHING;

-- Ticket event
INSERT INTO ticket_event
    (ticket_event_id, ticket_id, actor_user_id, occurred_at,
     event_type, from_status, to_status, narrative, visibility)
VALUES
    (
        'ac000000-0000-0000-0000-000000000001',
        'ab000000-0000-0000-0000-000000000001',
        '10000000-0000-0000-0000-000000000003',
        CURRENT_TIMESTAMP - INTERVAL '1 day',
        'status_change',
        'new',
        'in_progress',
        'Support engineer started investigating dashboard performance.',
        'internal'
    )
ON CONFLICT DO NOTHING;

-- Customer interaction
INSERT INTO customer_interaction
    (interaction_id, customer_id, contact_id, owner_user_id,
     ticket_id, opportunity_id, interaction_type, subject,
     notes, occurred_at, follow_up_at)
VALUES
    (
        'ad000000-0000-0000-0000-000000000001',
        '20000000-0000-0000-0000-000000000001',
        '30000000-0000-0000-0000-000000000001',
        '10000000-0000-0000-0000-000000000001',
        'ab000000-0000-0000-0000-000000000001',
        NULL,
        'support_follow_up',
        'Follow-up on dashboard performance issue',
        'Customer was informed that the support team is investigating.',
        CURRENT_TIMESTAMP - INTERVAL '1 day',
        CURRENT_TIMESTAMP + INTERVAL '1 day'
    )
ON CONFLICT DO NOTHING;

COMMIT;



BEGIN;

-- 21. KNOWLEDGE DOCUMENT
INSERT INTO knowledge_document
(document_id, repository_id, owner_user_id, external_document_key,
 title, document_type, audience, language_code, summary, is_archived)
VALUES
(
    'b1000000-0000-0000-0000-000000000001',
    '91000000-0000-0000-0000-000000000001',
    '10000000-0000-0000-0000-000000000001',
    'KB-DEMO-001',
    'Analytics Pro Performance Troubleshooting',
    'troubleshooting_guide',
    'customer_safe',
    'en',
    'Steps to diagnose slow Analytics Pro dashboards.',
    FALSE
)
ON CONFLICT DO NOTHING;

-- 22. DOCUMENT VERSION
INSERT INTO document_version
(document_version_id, document_id, approved_by, revision_label,
 source_uri, checksum, published_at, approved_at, review_due_at,
 approval_status, is_current, extracted_at, ingestion_status)
VALUES
(
    'b2000000-0000-0000-0000-000000000001',
    'b1000000-0000-0000-0000-000000000001',
    '10000000-0000-0000-0000-000000000001',
    'v1',
    'https://example.com/kb/analytics-pro-performance',
    'kb-demo-001-v1',
    CURRENT_TIMESTAMP - INTERVAL '10 days',
    CURRENT_TIMESTAMP - INTERVAL '10 days',
    CURRENT_DATE + 180,
    'approved',
    TRUE,
    CURRENT_TIMESTAMP,
    'indexed'
)
ON CONFLICT DO NOTHING;

-- 23. DOCUMENT PRODUCT SCOPE
INSERT INTO document_product_scope
(scope_id, document_version_id, product_id, product_version_id,
 applicability_notes)
VALUES
(
    'b3000000-0000-0000-0000-000000000001',
    'b2000000-0000-0000-0000-000000000001',
    '40000000-0000-0000-0000-000000000001',
    '50000000-0000-0000-0000-000000000001',
    'Applies to Analytics Pro 3.2'
)
ON CONFLICT DO NOTHING;

-- 24. DOCUMENT CHUNK
INSERT INTO document_chunk
(chunk_id, document_version_id, chunk_index, heading, page_number,
 section_anchor, content_text)
VALUES
(
    'b4000000-0000-0000-0000-000000000001',
    'b2000000-0000-0000-0000-000000000001',
    0,
    'Diagnosing slow dashboards',
    1,
    'performance-troubleshooting',
    'Check dashboard filters, query complexity, and peak usage. Review recent configuration changes and escalate persistent latency to support.'
)
ON CONFLICT DO NOTHING;

COMMIT;
