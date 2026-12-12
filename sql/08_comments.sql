-- Pathfinder Customer Success Database
-- Stage 8: business descriptions as PostgreSQL comments
--
-- NOT YET APPLIED. Review first, then run it yourself, for example:
--   docker exec -i pathfinder-postgres psql -U pathfinder_user -d pathfinder_db < sql/08_comments.sql
--
-- Why: the Knowledge Graph (knowledge_graph.py) reads these comments live
-- and gives them to Gemini, so business meaning lives with the schema
-- instead of in hand-maintained Markdown. Comments change no data, no
-- structure and no permissions; COMMENT ON simply replaces the previous
-- comment, so the file can be re-run safely after edits. Remove a comment
-- with: COMMENT ON TABLE x IS NULL;
--
-- The app works WITHOUT this file (Gemini then sees only names, types,
-- keys and values), but business words such as "CSM" or "renewal" are
-- then guessed from names alone.
--
-- Every comment is labelled with where it comes from:
--   [SCHEMA]   follows directly from the schema itself (a CHECK constraint
--              or a view definition in sql/01-06). Safe.
--   [CONFIRM]  plain-language description carried over from
--              nl_sql_claude/knowledge/table_descriptions.md. Those were
--              written from the column definitions during development and
--              have NOT been reviewed by a business owner. Please confirm.
--   [PERSONAL] marks personal data. The app never reads its values and
--              returns it only when the user explicitly asks. (These
--              columns are also caught by name rules in sql_validation.py;
--              the tag makes it explicit and covers future columns.)
-- The labels are only in this file, not in the comments themselves.
--
-- Deliberately NOT described: terms with more than one possible business
-- meaning (e.g. "revenue": ordered amount vs subscription price vs deal
-- value). Gemini should ask the user about those rather than us deciding.

BEGIN;

-- ------------------------------------------------------------
-- Tables and views                                     [CONFIRM]
-- ------------------------------------------------------------

COMMENT ON TABLE app_user IS 'Internal staff: employees, account owners, customer success managers (CSMs) and support agents.';
COMMENT ON TABLE customer IS 'Customer accounts (clients, companies, accounts) with industry, region, size and lifecycle status.';
COMMENT ON TABLE contact IS 'People who work at a customer (contacts, stakeholders) and their job title and role.';
COMMENT ON TABLE product IS 'Products we sell (product catalogue, product family).';
COMMENT ON TABLE product_version IS 'Released versions of each product and their end-of-support dates.';
COMMENT ON TABLE commercial_contract IS 'Signed commercial contracts with customers: contract number, dates and status.';
COMMENT ON TABLE opportunity_stage IS 'Sales pipeline stages and whether each stage is open, won or lost.';
COMMENT ON TABLE customer_assessment IS 'Customer health checks: health score (0-100), satisfaction score (1-5) and churn risk.';
COMMENT ON TABLE customer_goal IS 'Goals and risks tracked for each customer, with status and target date.';
COMMENT ON TABLE audit_event IS 'Technical change log of database edits.';
COMMENT ON TABLE subscription IS 'Product subscriptions held by customers: status, environment and cancellation date.';
COMMENT ON TABLE product_usage_snapshot IS 'Product usage per subscription and period: active users, provisioned (licensed) users, feature adoption %.';
COMMENT ON TABLE customisation IS 'Custom work delivered on a customer''s subscription.';
COMMENT ON TABLE support_contract IS 'Support agreements with customers: support level, support hours, dates and status.';
COMMENT ON TABLE opportunity IS 'Sales opportunities (deals, pipeline): type, estimated value, expected close date and stage.';
COMMENT ON TABLE opportunity_product IS 'Products included in a sales opportunity, with quantity and estimated value.';
COMMENT ON TABLE opportunity_stage_history IS 'History of sales stage changes for each opportunity.';
COMMENT ON TABLE document_repository IS 'Storage locations for documents.';
COMMENT ON TABLE contract_document IS 'Signed contract files: agreements, order forms and amendments.';
COMMENT ON TABLE contract_document_chunk IS 'Text passages extracted from contract files.';
COMMENT ON TABLE customer_order IS 'Confirmed customer orders and their fulfilment status.';
COMMENT ON TABLE customer_order_line IS 'Items and charges in each order: quantity, unit price, service dates, recurring or one-time.';
COMMENT ON TABLE order_line_discount IS 'Discounts applied to order lines.';
COMMENT ON TABLE subscription_term IS 'Commercial terms of a subscription over time: start and end dates, price, quantity, renewal date and auto-renew.';
COMMENT ON TABLE support_coverage IS 'What each support contract covers.';
COMMENT ON TABLE support_ticket IS 'Support tickets (cases, issues, incidents): severity, status, due dates and resolution.';
COMMENT ON TABLE ticket_event IS 'Activity history on support tickets: status changes, comments, escalations.';
COMMENT ON TABLE customer_interaction IS 'Meetings, calls, emails and other touchpoints with customers.';
COMMENT ON TABLE knowledge_document IS 'Product knowledge documents: manuals, FAQs, troubleshooting guides, brochures.';
COMMENT ON TABLE document_version IS 'Revisions of knowledge documents and their approval status.';
COMMENT ON TABLE document_product_scope IS 'Which products and versions a knowledge document applies to.';
COMMENT ON TABLE document_chunk IS 'Searchable passages from knowledge documents.';

COMMENT ON VIEW v_customer_profile IS 'Ready-made summary: each customer with account owner, customer success manager and latest health assessment.';
COMMENT ON VIEW v_current_subscriptions IS 'Ready-made summary: currently active subscription terms with customer and product.';
COMMENT ON VIEW v_active_issues IS 'Ready-made summary: open support tickets with customer, product, assigned agent and overdue flags.';
COMMENT ON VIEW v_open_opportunities IS 'Ready-made summary: open sales opportunities with stage and owner.';
COMMENT ON VIEW v_approved_product_documents IS 'Ready-made summary: approved, current knowledge documents and the products they cover.';

-- ------------------------------------------------------------
-- Columns whose business meaning is not clear from the name
-- ------------------------------------------------------------

-- [SCHEMA] v_customer_profile names these people "account owner" and
-- "customer success manager".
COMMENT ON COLUMN customer.account_owner_id IS 'The staff member who owns the account (account owner).';
COMMENT ON COLUMN customer.csm_user_id IS 'The customer success manager (CSM) responsible for the customer.';

-- [CONFIRM] carried over from the business rule in nl_sql_claude
-- (knowledge/business_rules.md): subscription start date = starts_on.
COMMENT ON COLUMN subscription_term.starts_on IS 'Start date of this subscription term. Use it for questions about when a subscription started.';
COMMENT ON COLUMN subscription_term.renewal_due_on IS 'Date by which the subscription term is due for renewal.';

-- [SCHEMA] same rule as the view v_current_subscriptions.
COMMENT ON COLUMN subscription.status IS 'Subscription status. Current subscriptions have status active or cancellation_scheduled and no cancellation date in the past (as in v_current_subscriptions).';
COMMENT ON COLUMN subscription.cancelled_effective_on IS 'Date from which a cancellation takes effect.';

-- [SCHEMA] same rule as the overdue flags in the view v_active_issues.
COMMENT ON COLUMN support_ticket.response_due_at IS 'Deadline for the first response. Overdue for response when this time is in the past.';
COMMENT ON COLUMN support_ticket.resolution_due_at IS 'Deadline for resolving the ticket. Overdue for resolution when this time is in the past and the ticket is still open (status new, assigned, in_progress, waiting_customer or waiting_internal).';

-- [CONFIRM] "licensed users" is a synonym carried over from the
-- product_usage_snapshot description.
COMMENT ON COLUMN product_usage_snapshot.provisioned_users IS 'Number of provisioned (licensed) users in the period.';

-- [CONFIRM] estimated deal value = pipeline value.
COMMENT ON COLUMN opportunity.estimated_value IS 'Estimated value of the deal (pipeline value), in currency_code.';

-- ------------------------------------------------------------
-- Personal data                                       [PERSONAL]
-- ------------------------------------------------------------

COMMENT ON COLUMN contact.full_name IS '[personal] Full name of the contact person.';
COMMENT ON COLUMN contact.email IS '[personal] Email address of the contact person.';
COMMENT ON COLUMN contact.phone IS '[personal] Phone number of the contact person.';
COMMENT ON COLUMN app_user.display_name IS '[personal] Name of the staff member.';
COMMENT ON COLUMN app_user.email IS '[personal] Email address of the staff member.';

COMMIT;
