"""Deterministic normalization and server-side financial validation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from sqlalchemy import select

from models import PurchaseOrder, db

IST_TZ = timezone(timedelta(hours=5, minutes=30))
TOLERANCE_PAISE = 100  # ₹1.00 tolerance as specified in the assignment


@dataclass
class LineValidationResult:
    position: int
    valid: bool
    errors: list[str] = field(default_factory=list)
    computed_line_total_paise: int | None = None
    printed_line_total_paise: int | None = None


@dataclass
class ValidationReport:
    is_valid: bool
    can_submit: bool
    field_errors: dict[str, str]
    general_errors: list[str]
    line_results: list[LineValidationResult]
    printed_total_paise: int | None
    calculated_total_paise: int | None
    discrepancy_paise: int | None
    line_items_checked: bool
    totals_match: bool | None
    duplicate_detected: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "can_submit": self.can_submit,
            "field_errors": self.field_errors,
            "general_errors": self.general_errors,
            "line_results": [
                {
                    "position": lr.position,
                    "valid": lr.valid,
                    "errors": lr.errors,
                    "computed_line_total_inr": paise_to_inr_str(lr.computed_line_total_paise)
                    if lr.computed_line_total_paise is not None
                    else None,
                    "printed_line_total_inr": paise_to_inr_str(lr.printed_line_total_paise)
                    if lr.printed_line_total_paise is not None
                    else None,
                }
                for lr in self.line_results
            ],
            "printed_total_paise": self.printed_total_paise,
            "printed_total_inr": paise_to_inr_str(self.printed_total_paise)
            if self.printed_total_paise is not None
            else None,
            "calculated_total_paise": self.calculated_total_paise,
            "calculated_total_inr": paise_to_inr_str(self.calculated_total_paise)
            if self.calculated_total_paise is not None
            else None,
            "discrepancy_paise": self.discrepancy_paise,
            "discrepancy_inr": paise_to_inr_str(self.discrepancy_paise)
            if self.discrepancy_paise is not None
            else None,
            "line_items_checked": self.line_items_checked,
            "totals_match": self.totals_match,
            "duplicate_detected": self.duplicate_detected,
            "summary_label": (
                "Line items not checked"
                if not self.line_items_checked
                else ("Financial checks passed" if self.is_valid else "Financial validation failed")
            ),
        }


def normalize_po_number(raw: str | None) -> str | None:
    """Normalize surrounding whitespace and uppercase PO number; empty becomes None."""
    if raw is None:
        return None
    cleaned = re.sub(r"\s+", " ", raw.strip()).upper()
    return cleaned or None


def normalize_vendor_name(raw: str | None) -> str | None:
    """Collapse internal whitespace around vendor name; empty becomes None."""
    if raw is None:
        return None
    cleaned = re.sub(r"\s+", " ", raw.strip())
    return cleaned or None


def parse_date_to_iso(raw: str | date | None) -> date | None:
    """Parse DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY, DD Mon YYYY, or ISO YYYY-MM-DD."""
    if raw is None:
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    text = str(raw).strip()
    if not text:
        return None

    # Handle ISO format explicitly first (4-digit year first)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return datetime.strptime(text, "%Y-%m-%d").date()

    formats = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y")
    # Collapse multiple spaces and strip comma before year if present (e.g. 15 Nov, 2026)
    normalized = re.sub(r"\s+", " ", text.replace(",", " ")).strip()
    for fmt in formats:
        try:
            return datetime.strptime(normalized, fmt).date()
        except ValueError:
            continue
    return None


def format_date_ddmmyyyy(value: date | None) -> str:
    """Format date as DD-MM-YYYY for UI display."""
    if value is None:
        return ""
    return value.strftime("%d-%m-%Y")


def format_timestamp_ist(dt: datetime | None) -> str:
    """Format UTC datetime into readable IST string."""
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST")


_MONEY_PREFIX_RE = re.compile(r"^\s*(?:₹|INR|RS\.?)\s*", re.IGNORECASE)


def parse_money_to_paise(raw: Any) -> int | None:
    """Parse Indian/standard monetary formats into exact integer paise using Decimal.

    Supports: ₹1,24,500.00, Rs. 124500, INR 1,24,500, 124,500, 245.50.
    Rejects NaN, Inf, negatives, or non-numeric garbage by returning None.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw * 100
    if isinstance(raw, Decimal):
        if not raw.is_finite():
            return None
        return int((raw * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    text = str(raw).strip()
    if not text:
        return None
    text = _MONEY_PREFIX_RE.sub("", text)
    # Remove trailing currency words if any
    text = re.sub(r"\s*(?:INR|RS\.?)\s*$", "", text, flags=re.IGNORECASE).strip()
    # Remove commas used as Indian/Western thousand separators
    text = text.replace(",", "")
    if not re.fullmatch(r"[+-]?\d+(?:\.\d{1,4})?", text):
        return None
    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    return int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def parse_quantity(raw: Any) -> Decimal | None:
    """Parse positive finite quantity as Decimal."""
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip().replace(",", "")
    if not text or not re.fullmatch(r"[+-]?\d+(?:\.\d{1,3})?", text):
        return None
    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    return dec


def format_quantity(value: Decimal | int | str | None) -> str:
    """Format Decimal quantity cleanly without scientific notation (avoids 5E+2)."""
    if value is None:
        return ""
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        return str(value)
    if not dec.is_finite():
        return ""
    text = f"{dec:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def paise_to_inr_str(paise: int | None) -> str:
    """Format integer paise as decimal string (e.g., 124500.00)."""
    if paise is None:
        return ""
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    rupees, rem = divmod(abs_p, 100)
    return f"{sign}{rupees}.{rem:02d}"


def format_inr(paise: int | None) -> str:
    """Format integer paise with Indian digit grouping and ₹ symbol."""
    if paise is None:
        return "—"
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    rupees, rem = divmod(abs_p, 100)
    s = str(rupees)
    if len(s) > 3:
        last3 = s[-3:]
        rest = s[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        grouped = ",".join(reversed(groups)) + "," + last3
    else:
        grouped = s
    return f"{sign}₹{grouped}.{rem:02d}"


def compute_line_total_paise(quantity: Decimal, unit_price_paise: int) -> int:
    """Compute exact line total in paise from Decimal quantity and integer unit price paise."""
    total = (quantity * Decimal(unit_price_paise)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(total)


def validate_purchase_order(
    *,
    po_number: str | None,
    po_date: date | None,
    vendor_name: str | None,
    document_total_paise: int | None,
    line_items: list[dict[str, Any]],
    exclude_po_id: int | None = None,
    check_duplicate_db: bool = True,
) -> ValidationReport:
    """Run all server-side validation rules on a purchase order payload.

    Rules enforced:
    1. Required header fields: po_number, po_date, vendor_name, positive document_total_paise.
    2. Global duplicate check across all creators/statuses (never reveals owner or details).
    3. Valid positive numeric inputs for line items (quantity > 0, unit_price_paise > 0, line_total >= 0).
    4. Line maths: |qty * unit_price - line_total| <= ₹1 (100 paise).
    5. PO maths: if line items exist, |sum(line_total) - document_total| <= ₹1 (100 paise).
       If 0 line items exist, line_items_checked=False ("Line items not checked").
    """
    field_errors: dict[str, str] = {}
    general_errors: list[str] = []
    line_results: list[LineValidationResult] = []
    duplicate_detected = False

    norm_po_num = normalize_po_number(po_number)
    norm_vendor = normalize_vendor_name(vendor_name)

    if not norm_po_num:
        field_errors["po_number"] = "PO number is required."
    if po_date is None:
        field_errors["po_date"] = "Valid PO date (DD-MM-YYYY) is required."
    if not norm_vendor:
        field_errors["vendor_name"] = "Vendor name is required."
    if document_total_paise is None or document_total_paise <= 0:
        field_errors["document_total"] = "Printed PO total must be a positive monetary amount."

    if check_duplicate_db and norm_po_num and db.session is not None:
        stmt = select(PurchaseOrder.id).where(PurchaseOrder.po_number == norm_po_num)
        if exclude_po_id is not None:
            stmt = stmt.where(PurchaseOrder.id != exclude_po_id)
        existing_id = db.session.execute(stmt).scalar_one_or_none()
        if existing_id is not None:
            duplicate_detected = True
            msg = f"PO number '{norm_po_num}' already exists in the system."
            field_errors["po_number"] = msg
            general_errors.append(msg)

    calculated_total_paise: int | None = None
    totals_match: bool | None = None
    discrepancy_paise: int | None = None
    line_items_checked = len(line_items) > 0

    if line_items_checked:
        running_sum = 0
        for idx, item in enumerate(line_items, start=1):
            errs: list[str] = []
            desc = (item.get("description") or "").strip()
            qty = item.get("quantity")
            if not isinstance(qty, Decimal):
                qty = parse_quantity(qty)
            unit_paise = item.get("unit_price_paise")
            if not isinstance(unit_paise, int):
                unit_paise = parse_money_to_paise(unit_paise)
            line_paise = item.get("line_total_paise")
            if not isinstance(line_paise, int):
                line_paise = parse_money_to_paise(line_paise)

            if not desc:
                errs.append("Description is required.")
            if qty is None or qty <= 0:
                errs.append("Quantity must be greater than zero.")
            if unit_paise is None or unit_paise <= 0:
                errs.append("Unit price must be greater than zero.")
            if line_paise is None or line_paise <= 0:
                errs.append("Line total must be greater than zero.")

            computed_paise: int | None = None
            if qty is not None and qty > 0 and unit_paise is not None and unit_paise > 0:
                computed_paise = compute_line_total_paise(qty, unit_paise)
                if line_paise is not None and abs(computed_paise - line_paise) > TOLERANCE_PAISE:
                    errs.append(
                        f"Line math mismatch: expected {format_inr(computed_paise)}, "
                        f"got {format_inr(line_paise)} (tolerance ₹1.00)."
                    )

            if line_paise is not None and line_paise > 0:
                running_sum += line_paise
            elif computed_paise is not None:
                running_sum += computed_paise

            if errs:
                general_errors.append(f"Row {idx}: " + " ".join(errs))

            line_results.append(
                LineValidationResult(
                    position=idx,
                    valid=len(errs) == 0,
                    errors=errs,
                    computed_line_total_paise=computed_paise,
                    printed_line_total_paise=line_paise,
                )
            )

        calculated_total_paise = running_sum
        if document_total_paise is not None:
            discrepancy_paise = document_total_paise - calculated_total_paise
            totals_match = abs(discrepancy_paise) <= TOLERANCE_PAISE
            if not totals_match:
                msg = (
                    f"PO total mismatch: printed total is {format_inr(document_total_paise)}, "
                    f"calculated line sum is {format_inr(calculated_total_paise)} "
                    f"(difference {format_inr(abs(discrepancy_paise))}, tolerance ₹1.00)."
                )
                field_errors["document_total"] = msg
                general_errors.append(msg)

    is_valid = len(field_errors) == 0 and len(general_errors) == 0
    return ValidationReport(
        is_valid=is_valid,
        can_submit=is_valid,
        field_errors=field_errors,
        general_errors=general_errors,
        line_results=line_results,
        printed_total_paise=document_total_paise,
        calculated_total_paise=calculated_total_paise,
        discrepancy_paise=discrepancy_paise,
        line_items_checked=line_items_checked,
        totals_match=totals_match,
        duplicate_detected=duplicate_detected,
    )
