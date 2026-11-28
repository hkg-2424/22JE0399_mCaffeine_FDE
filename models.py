"""SQLAlchemy database engine, session management, and ORM models."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    create_engine,
    event,
    func,
    text,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    scoped_session,
    sessionmaker,
)


PO_STATUSES = ("DRAFT", "SUBMITTED", "APPROVED", "REJECTED")
WORKFLOW_ACTIONS = ("SUBMIT", "APPROVE", "REJECT", "RESUBMIT")
ACCESS_REQUEST_STATUSES = ("PENDING", "APPROVED", "REJECTED")


def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class User(Base):
    """Application user with Creator, Approver, and Administrator capabilities."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    full_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_creator: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_approver: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )

    purchase_orders: Mapped[list["PurchaseOrder"]] = relationship(
        back_populates="creator", foreign_keys="PurchaseOrder.creator_id"
    )
    actions: Mapped[list["POActionHistory"]] = relationship(back_populates="actor")

    def role_labels(self) -> list[str]:
        roles: list[str] = []
        if self.is_creator:
            roles.append("Creator")
        if self.is_approver:
            roles.append("Approver")
        if self.is_admin:
            roles.append("Administrator")
        return roles

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "email": self.email,
            "is_creator": self.is_creator,
            "is_approver": self.is_approver,
            "is_admin": self.is_admin,
            "is_active": self.is_active,
            "roles": self.role_labels(),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PurchaseOrder(Base):
    """Purchase order header, workflow status, soft-delete metadata, and private PDF object reference."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED')",
            name="ck_purchase_orders_status",
        ),
        Index("ix_purchase_orders_creator_status", "creator_id", "status"),
        Index("ix_purchase_orders_status_updated", "status", "updated_at"),
        Index("ix_purchase_orders_deleted_status", "is_deleted", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Nullable so unreadable/manual drafts can exist before PO number entry;
    # non-null normalized PO numbers remain globally unique across all records (even soft-deleted drafts).
    po_number: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    po_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    vendor_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    document_total_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT")
    creator_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    original_pdf_storage_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    ocr_cached_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_cached_words_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )

    creator: Mapped["User"] = relationship(
        back_populates="purchase_orders", foreign_keys=[creator_id]
    )
    deleted_by: Mapped["User | None"] = relationship(foreign_keys=[deleted_by_id])
    line_items: Mapped[list["POLineItem"]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        order_by="POLineItem.position",
    )
    action_history: Mapped[list["POActionHistory"]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        order_by="POActionHistory.server_timestamp, POActionHistory.id",
    )


class POLineItem(Base):
    """Individual PO line item with exact decimal quantity and integer paise prices."""

    __tablename__ = "po_line_items"
    __table_args__ = (Index("ix_po_line_items_po_position", "po_id", "position"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="line_items")


class POActionHistory(Base):
    """Append-only workflow audit history for submit, approve, reject, and resubmit."""

    __tablename__ = "po_action_history"
    __table_args__ = (
        CheckConstraint(
            "action IN ('SUBMIT', 'APPROVE', 'REJECT', 'RESUBMIT')",
            name="ck_po_action_history_action",
        ),
        Index("ix_po_action_history_po_time", "po_id", "server_timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    server_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="action_history")
    actor: Mapped["User"] = relationship(back_populates="actions")


class EmployeeAccessRequest(Base):
    """Employee onboarding access request awaiting Administrator review."""

    __tablename__ = "employee_access_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name="ck_employee_access_requests_status",
        ),
        Index(
            "uq_access_request_pending_username",
            "username",
            unique=True,
            sqlite_where=text("status = 'PENDING'"),
            postgresql_where=text("status = 'PENDING'"),
        ),
        Index("ix_access_requests_status_created", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    assigned_is_creator: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    assigned_is_approver: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    reviewed_by_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    review_remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    reviewed_by: Mapped["User | None"] = relationship(foreign_keys=[reviewed_by_id])
    created_user: Mapped["User | None"] = relationship(foreign_keys=[created_user_id])


class AdminAuditHistory(Base):
    """Append-only administrative and PO-archival audit timeline."""

    __tablename__ = "admin_audit_history"
    __table_args__ = (
        Index("ix_admin_audit_time", "server_timestamp"),
        Index("ix_admin_audit_actor", "actor_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    access_request_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("employee_access_requests.id", ondelete="SET NULL"), nullable=True
    )
    target_po_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("purchase_orders.id", ondelete="SET NULL"), nullable=True
    )
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    server_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )

    actor: Mapped["User"] = relationship(foreign_keys=[actor_id])
    target_user: Mapped["User | None"] = relationship(foreign_keys=[target_user_id])
    access_request: Mapped["EmployeeAccessRequest | None"] = relationship(
        foreign_keys=[access_request_id]
    )
    target_po: Mapped["PurchaseOrder | None"] = relationship(foreign_keys=[target_po_id])


class DatabaseManager:
    """Holds SQLAlchemy engine and request-scoped session factory."""

    def __init__(self) -> None:
        self.engine = None
        self.session_factory = None
        self.session = None

    def init_app(self, database_url: str) -> None:
        is_sqlite = database_url.startswith("sqlite")
        engine_kwargs: dict[str, Any] = {"future": True}
        if is_sqlite:
            engine_kwargs["connect_args"] = {"check_same_thread": False}
        else:
            engine_kwargs["pool_pre_ping"] = True
            engine_kwargs["pool_recycle"] = 300
            engine_kwargs["pool_size"] = 5
            engine_kwargs["max_overflow"] = 5

        self.engine = create_engine(database_url, **engine_kwargs)
        if is_sqlite:
            @event.listens_for(self.engine, "connect")
            def _set_sqlite_pragma(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, expire_on_commit=False
        )
        self.session = scoped_session(self.session_factory)

    def create_all(self) -> None:
        if self.engine is None:
            raise RuntimeError("DatabaseManager is not initialized.")
        Base.metadata.create_all(bind=self.engine)


db = DatabaseManager()
