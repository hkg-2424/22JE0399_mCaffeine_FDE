"""Backward-compatible idempotent schema migrations for existing SQLite/PostgreSQL databases.

Adds enterprise columns (user flags, soft-delete fields on DRAFT POs) and indexes
without dropping or resetting existing tables or rows.
"""

from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def apply_backward_compatible_migrations(engine: Engine) -> None:
    """Inspect live tables and safely add any missing enterprise columns/indexes."""
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    is_sqlite = engine.dialect.name == "sqlite"

    statements: list[str] = []

    if "users" in existing_tables:
        user_cols = {col["name"] for col in inspector.get_columns("users")}
        if "full_name" not in user_cols:
            statements.append("ALTER TABLE users ADD COLUMN full_name VARCHAR(120)")
        if "is_admin" not in user_cols:
            default_expr = "0" if is_sqlite else "FALSE"
            statements.append(
                f"ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT {default_expr}"
            )
        if "is_active" not in user_cols:
            default_expr = "1" if is_sqlite else "TRUE"
            statements.append(
                f"ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT {default_expr}"
            )

    if "purchase_orders" in existing_tables:
        po_cols = {col["name"] for col in inspector.get_columns("purchase_orders")}
        if "is_deleted" not in po_cols:
            default_expr = "0" if is_sqlite else "FALSE"
            statements.append(
                f"ALTER TABLE purchase_orders ADD COLUMN is_deleted BOOLEAN NOT NULL DEFAULT {default_expr}"
            )
        if "deleted_at" not in po_cols:
            col_type = "DATETIME" if is_sqlite else "TIMESTAMPTZ"
            statements.append(f"ALTER TABLE purchase_orders ADD COLUMN deleted_at {col_type}")
        if "deleted_by_id" not in po_cols:
            if is_sqlite:
                statements.append("ALTER TABLE purchase_orders ADD COLUMN deleted_by_id INTEGER")
            else:
                statements.append(
                    "ALTER TABLE purchase_orders ADD COLUMN deleted_by_id INTEGER REFERENCES users(id) ON DELETE RESTRICT"
                )
        if "ocr_cached_text" not in po_cols:
            statements.append("ALTER TABLE purchase_orders ADD COLUMN ocr_cached_text TEXT")
        if "ocr_cached_words_json" not in po_cols:
            statements.append("ALTER TABLE purchase_orders ADD COLUMN ocr_cached_words_json TEXT")
        statements.append(
            "CREATE INDEX IF NOT EXISTS ix_purchase_orders_deleted_status ON purchase_orders (is_deleted, status)"
        )

    if not statements:
        return

    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))
