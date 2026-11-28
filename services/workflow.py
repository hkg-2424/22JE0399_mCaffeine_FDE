"""Purchase order state machine, atomic transitions, and append-only audit history."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

from models import POActionHistory, POLineItem, PurchaseOrder, User, db, utc_now
from services.authorization import (
    AuthorizationError,
    get_authorized_po_for_creator_mutation,
    get_authorized_po_for_decision,
)
from services.validation import (
    ValidationReport,
    normalize_po_number,
    normalize_vendor_name,
    parse_date_to_iso,
    parse_money_to_paise,
    parse_quantity,
    validate_purchase_order,
)


class ValidationException(Exception):
    """Raised when PO contents fail server-side validation."""

    def __init__(self, report: ValidationReport, message: str | None = None) -> None:
        self.report = report
        self.message = message or (
            report.general_errors[0]
            if report.general_errors
            else next(iter(report.field_errors.values()), "Validation failed.")
        )
        super().__init__(self.message)


class DuplicatePOError(Exception):
    """Raised on DB unique constraint violation for po_number without leaking details."""

    def __init__(self, po_number: str) -> None:
        self.po_number = po_number
        super().__init__(f"PO number '{po_number}' already exists in the system.")


def _parse_line_items_payload(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_items, start=1):
        parsed.append(
            {
                "position": idx,
                "sku": (item.get("sku") or "").strip() or None,
                "description": (item.get("description") or "").strip(),
                "quantity": parse_quantity(item.get("quantity")),
                "unit_price_paise": parse_money_to_paise(
                    item.get("unit_price_paise")
                    if item.get("unit_price_paise") is not None
                    else item.get("unit_price")
                ),
                "line_total_paise": parse_money_to_paise(
                    item.get("line_total_paise")
                    if item.get("line_total_paise") is not None
                    else item.get("line_total")
                ),
            }
        )
    return parsed


def update_po_contents(
    user: User,
    po_id: int,
    *,
    po_number: str | None,
    po_date: str | date | None,
    vendor_name: str | None,
    document_total: Any,
    raw_line_items: list[dict[str, Any]],
) -> tuple[PurchaseOrder, ValidationReport]:
    """Update an editable (DRAFT or REJECTED) PO safely inside a locked transaction."""
    po = get_authorized_po_for_creator_mutation(user, po_id)

    norm_num = normalize_po_number(po_number)
    parsed_date = parse_date_to_iso(po_date)
    norm_vendor = normalize_vendor_name(vendor_name)
    total_paise = (
        document_total
        if isinstance(document_total, int)
        else parse_money_to_paise(document_total)
    )
    parsed_lines = _parse_line_items_payload(raw_line_items)

    # Atomic conditional update ensures a concurrent submit cannot be overwritten by a late edit
    try:
        now = utc_now()
        res = db.session.execute(
            update(PurchaseOrder)
            .where(
                PurchaseOrder.id == po.id,
                PurchaseOrder.creator_id == user.id,
                PurchaseOrder.status.in_(("DRAFT", "REJECTED")),
                PurchaseOrder.is_deleted.is_(False),
            )
            .values(
                po_number=norm_num,
                po_date=parsed_date,
                vendor_name=norm_vendor,
                document_total_paise=total_paise,
                updated_at=now,
            )
        )
        if res.rowcount != 1:
            db.session.rollback()
            raise AuthorizationError(
                "Purchase order is no longer editable due to a concurrent status change.", 409
            )

        db.session.execute(delete(POLineItem).where(POLineItem.po_id == po.id))
        for idx, item in enumerate(parsed_lines, start=1):
            qty = item["quantity"] if item["quantity"] is not None else Decimal("0")
            unit_p = item["unit_price_paise"] if item["unit_price_paise"] is not None else 0
            line_p = item["line_total_paise"] if item["line_total_paise"] is not None else 0
            db.session.add(
                POLineItem(
                    po_id=po.id,
                    position=idx,
                    sku=item["sku"],
                    description=item["description"],
                    quantity=qty,
                    unit_price_paise=unit_p,
                    line_total_paise=line_p,
                )
            )
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        if norm_num:
            raise DuplicatePOError(norm_num) from exc
        raise

    db.session.expire_all()
    updated_po = get_authorized_po_for_creator_mutation(user, po_id)
    report = evaluate_po_validation(updated_po)
    return updated_po, report


def evaluate_po_validation(po: PurchaseOrder) -> ValidationReport:
    """Evaluate validation rules on a persisted PurchaseOrder ORM object."""
    items = [
        {
            "sku": li.sku,
            "description": li.description,
            "quantity": li.quantity,
            "unit_price_paise": li.unit_price_paise,
            "line_total_paise": li.line_total_paise,
        }
        for li in po.line_items
    ]
    return validate_purchase_order(
        po_number=po.po_number,
        po_date=po.po_date,
        vendor_name=po.vendor_name,
        document_total_paise=po.document_total_paise,
        line_items=items,
        exclude_po_id=po.id,
        check_duplicate_db=True,
    )


def submit_po(user: User, po_id: int, remark: str | None = None) -> PurchaseOrder:
    """Validate and atomically transition a PO from DRAFT/REJECTED -> SUBMITTED."""
    po = get_authorized_po_for_creator_mutation(user, po_id)
    report = evaluate_po_validation(po)
    if not report.can_submit:
        raise ValidationException(report)

    expected_status = po.status
    action_name = "RESUBMIT" if expected_status == "REJECTED" else "SUBMIT"
    clean_remark = (remark or "").strip() or None
    now = utc_now()

    try:
        res = db.session.execute(
            update(PurchaseOrder)
            .where(
                PurchaseOrder.id == po.id,
                PurchaseOrder.creator_id == user.id,
                PurchaseOrder.status == expected_status,
                PurchaseOrder.is_deleted.is_(False),
            )
            .values(status="SUBMITTED", updated_at=now)
        )
        if res.rowcount != 1:
            db.session.rollback()
            raise AuthorizationError(
                "Concurrent modification prevented submission. Refresh and try again.", 409
            )

        db.session.add(
            POActionHistory(
                po_id=po.id,
                actor_id=user.id,
                action=action_name,
                remark=clean_remark,
                server_timestamp=now,
            )
        )
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        if po.po_number:
            raise DuplicatePOError(po.po_number) from exc
        raise

    db.session.expire_all()
    return db.session.get(PurchaseOrder, po.id)


def approve_po(user: User, po_id: int, remark: str | None = None) -> PurchaseOrder:
    """Atomically transition SUBMITTED -> APPROVED and append audit history."""
    po = get_authorized_po_for_decision(user, po_id)
    clean_remark = (remark or "").strip() or None
    now = utc_now()

    res = db.session.execute(
        update(PurchaseOrder)
        .where(
            PurchaseOrder.id == po.id,
            PurchaseOrder.status == "SUBMITTED",
            PurchaseOrder.creator_id != user.id,
            PurchaseOrder.is_deleted.is_(False),
        )
        .values(status="APPROVED", updated_at=now)
    )
    if res.rowcount != 1:
        db.session.rollback()
        raise AuthorizationError(
            "Purchase order has already been decided or changed state.", 409
        )

    db.session.add(
        POActionHistory(
            po_id=po.id,
            actor_id=user.id,
            action="APPROVE",
            remark=clean_remark,
            server_timestamp=now,
        )
    )
    db.session.commit()
    db.session.expire_all()
    return db.session.get(PurchaseOrder, po.id)


def reject_po(user: User, po_id: int, reason: str | None) -> PurchaseOrder:
    """Atomically transition SUBMITTED -> REJECTED with mandatory non-empty reason."""
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise AuthorizationError("A non-empty rejection reason is required.", 400)

    po = get_authorized_po_for_decision(user, po_id)
    now = utc_now()

    res = db.session.execute(
        update(PurchaseOrder)
        .where(
            PurchaseOrder.id == po.id,
            PurchaseOrder.status == "SUBMITTED",
            PurchaseOrder.creator_id != user.id,
            PurchaseOrder.is_deleted.is_(False),
        )
        .values(status="REJECTED", updated_at=now)
    )
    if res.rowcount != 1:
        db.session.rollback()
        raise AuthorizationError(
            "Purchase order has already been decided or changed state.", 409
        )

    db.session.add(
        POActionHistory(
            po_id=po.id,
            actor_id=user.id,
            action="REJECT",
            remark=clean_reason,
            server_timestamp=now,
        )
    )
    db.session.commit()
    db.session.expire_all()
    return db.session.get(PurchaseOrder, po.id)
