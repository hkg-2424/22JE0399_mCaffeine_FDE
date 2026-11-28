-- PostgreSQL Schema for PEP Procurement Hub
-- Mirrors SQLAlchemy definitions in models.py

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    email VARCHAR(255) UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    is_creator BOOLEAN NOT NULL DEFAULT FALSE,
    is_approver BOOLEAN NOT NULL DEFAULT FALSE,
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
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_purchase_orders_creator_status
    ON purchase_orders (creator_id, status);

CREATE INDEX IF NOT EXISTS ix_purchase_orders_status_updated
    ON purchase_orders (status, updated_at);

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
