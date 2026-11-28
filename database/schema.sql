-- PostgreSQL Schema for PEP Procurement Hub
-- Mirrors SQLAlchemy definitions in models.py

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    full_name VARCHAR(120),
    email VARCHAR(255) UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    is_creator BOOLEAN NOT NULL DEFAULT FALSE,
    is_approver BOOLEAN NOT NULL DEFAULT FALSE,
    is_admin BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id SERIAL PRIMARY KEY,
    po_number VARCHAR(100) UNIQUE,
    po_date DATE,
    vendor_name VARCHAR(255),
    document_total_paise BIGINT,
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
        CONSTRAINT ck_purchase_orders_status CHECK (status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED')),
    creator_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    original_pdf_storage_path VARCHAR(512),
    original_filename VARCHAR(255),
    extraction_method VARCHAR(32) NOT NULL DEFAULT 'manual',
    ocr_cached_text TEXT,
    ocr_cached_words_json TEXT,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    deleted_at TIMESTAMPTZ,
    deleted_by_id INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_purchase_orders_creator_status
    ON purchase_orders (creator_id, status);

CREATE INDEX IF NOT EXISTS ix_purchase_orders_status_updated
    ON purchase_orders (status, updated_at);

CREATE INDEX IF NOT EXISTS ix_purchase_orders_deleted_status
    ON purchase_orders (is_deleted, status);

CREATE TABLE IF NOT EXISTS po_line_items (
    id SERIAL PRIMARY KEY,
    po_id INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 1,
    sku VARCHAR(100),
    description TEXT NOT NULL DEFAULT '',
    quantity NUMERIC(14, 3) NOT NULL,
    unit_price_paise BIGINT NOT NULL,
    line_total_paise BIGINT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_po_line_items_po_position
    ON po_line_items (po_id, position);

CREATE TABLE IF NOT EXISTS po_action_history (
    id SERIAL PRIMARY KEY,
    po_id INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
    actor_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    action VARCHAR(32) NOT NULL
        CONSTRAINT ck_po_action_history_action CHECK (action IN ('SUBMIT', 'APPROVE', 'REJECT', 'RESUBMIT')),
    remark TEXT,
    server_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_po_action_history_po_time
    ON po_action_history (po_id, server_timestamp);

CREATE TABLE IF NOT EXISTS employee_access_requests (
    id SERIAL PRIMARY KEY,
    full_name VARCHAR(120) NOT NULL,
    username VARCHAR(64) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    reason TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CONSTRAINT ck_employee_access_requests_status CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
    assigned_is_creator BOOLEAN,
    assigned_is_approver BOOLEAN,
    reviewed_by_id INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    review_remark TEXT,
    created_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_access_request_pending_username
    ON employee_access_requests (username) WHERE status = 'PENDING';

CREATE INDEX IF NOT EXISTS ix_access_requests_status_created
    ON employee_access_requests (status, created_at);

CREATE TABLE IF NOT EXISTS admin_audit_history (
    id SERIAL PRIMARY KEY,
    actor_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    action VARCHAR(64) NOT NULL,
    target_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    access_request_id INTEGER REFERENCES employee_access_requests(id) ON DELETE SET NULL,
    target_po_id INTEGER REFERENCES purchase_orders(id) ON DELETE SET NULL,
    details TEXT,
    remark TEXT,
    server_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_admin_audit_time ON admin_audit_history (server_timestamp);
CREATE INDEX IF NOT EXISTS ix_admin_audit_actor ON admin_audit_history (actor_id);
