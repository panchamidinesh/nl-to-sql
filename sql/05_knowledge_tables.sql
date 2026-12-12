
BEGIN;

-- 1. One logical product knowledge document
CREATE TABLE IF NOT EXISTS knowledge_document (
    document_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    repository_id UUID NOT NULL
        REFERENCES document_repository(repository_id),
    owner_user_id UUID NOT NULL
        REFERENCES app_user(user_id),

    external_document_key TEXT NOT NULL,
    title TEXT NOT NULL,
    document_type TEXT NOT NULL
        CHECK (document_type IN (
            'manual', 'troubleshooting_guide', 'faq',
            'brochure', 'case_study', 'presentation'
        )),
    audience TEXT NOT NULL
        CHECK (audience IN ('internal', 'customer_safe')),
    language_code TEXT NOT NULL DEFAULT 'en',
    summary TEXT,
    is_archived BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (repository_id, external_document_key)
);

-- 2. Immutable revisions of each logical document
CREATE TABLE IF NOT EXISTS document_version (
    document_version_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL
        REFERENCES knowledge_document(document_id),

    approved_by UUID REFERENCES app_user(user_id),
    revision_label TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    checksum TEXT NOT NULL,

    published_at TIMESTAMPTZ,
    approved_at TIMESTAMPTZ,
    review_due_at TIMESTAMPTZ,

    approval_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (approval_status IN (
            'draft', 'pending_review', 'approved', 'rejected'
        )),
    is_current BOOLEAN NOT NULL DEFAULT FALSE,
    extracted_at TIMESTAMPTZ,
    ingestion_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (ingestion_status IN (
            'pending', 'processing', 'indexed', 'failed'
        )),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (document_id, revision_label),

    CHECK (
        approval_status <> 'approved'
        OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)
    )
);

-- At most one current revision per logical document
CREATE UNIQUE INDEX IF NOT EXISTS uq_document_one_current_version
    ON document_version(document_id)
    WHERE is_current = TRUE;

-- 3. Products and versions a document revision applies to
CREATE TABLE IF NOT EXISTS document_product_scope (
    scope_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_version_id UUID NOT NULL
        REFERENCES document_version(document_version_id),
    product_id UUID NOT NULL REFERENCES product(product_id),
    product_version_id UUID REFERENCES product_version(product_version_id),
    applicability_notes TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Prevent duplicate all-version scopes
CREATE UNIQUE INDEX IF NOT EXISTS uq_scope_all_versions
    ON document_product_scope(document_version_id, product_id)
    WHERE product_version_id IS NULL;

-- Prevent duplicate version-specific scopes
CREATE UNIQUE INDEX IF NOT EXISTS uq_scope_specific_version
    ON document_product_scope(
        document_version_id, product_id, product_version_id
    )
    WHERE product_version_id IS NOT NULL;

-- 4. Searchable passages extracted from a document revision
CREATE TABLE IF NOT EXISTS document_chunk (
    chunk_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_version_id UUID NOT NULL
        REFERENCES document_version(document_version_id),

    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    heading TEXT,
    page_number INTEGER CHECK (page_number IS NULL OR page_number > 0),
    section_anchor TEXT,
    content_text TEXT NOT NULL,
    search_vector TSVECTOR,
    embedding_reference TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (document_version_id, chunk_index)
);

-- Indexes for joins and full-text search
CREATE INDEX IF NOT EXISTS idx_knowledge_document_repository
    ON knowledge_document(repository_id);

CREATE INDEX IF NOT EXISTS idx_document_version_document
    ON document_version(document_id);

CREATE INDEX IF NOT EXISTS idx_document_scope_product
    ON document_product_scope(product_id, product_version_id);

CREATE INDEX IF NOT EXISTS idx_document_chunk_version
    ON document_chunk(document_version_id);

CREATE INDEX IF NOT EXISTS idx_document_chunk_search
    ON document_chunk USING GIN(search_vector);

COMMIT;
