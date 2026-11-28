"""Server-side validation, tolerance, header-only, and duplicate prevention tests."""

from __future__ import annotations

from services.validation import parse_date_to_iso, parse_money_to_paise, validate_purchase_order
from tests.conftest import api_patch, api_post, auth_client


def test_currency_and_date_normalization():
    assert parse_money_to_paise("₹1,24,500.00") == 12450000
    assert parse_money_to_paise("Rs. 124500") == 12450000
    assert parse_money_to_paise("INR 1,24,500") == 12450000
    assert parse_money_to_paise("124,500") == 12450000
    assert parse_money_to_paise("₹245.50") == 24550
    assert parse_money_to_paise("NaN") is None
    assert parse_money_to_paise("Infinity") is None

    assert parse_date_to_iso("15-11-2026").isoformat() == "2026-11-15"
    assert parse_date_to_iso("15/11/2026").isoformat() == "2026-11-15"
    assert parse_date_to_iso("15.11.2026").isoformat() == "2026-11-15"
    assert parse_date_to_iso("15 Nov 2026").isoformat() == "2026-11-15"


def test_global_duplicate_detection_across_users_without_leak(app):
    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")

    first = api_post(
        c1,
        "/api/pos",
        {
            "po_number": "  po-2026-501 ",
            "po_date": "15-11-2026",
            "vendor_name": "ABC Industries",
            "document_total": "1000",
        },
    )
    assert first.status_code == 201
    assert first.get_json()["po_number"] == "PO-2026-501"

    dup = api_post(
        c2,
        "/api/pos",
        {
            "po_number": "PO-2026-501",
            "po_date": "16-11-2026",
            "vendor_name": "Secret Vendor",
            "document_total": "2000",
        },
    )
    assert dup.status_code == 409
    err_msg = dup.get_json()["error"]
    assert "already exists" in err_msg.lower()
    assert "creator1" not in err_msg
    assert "ABC Industries" not in err_msg


def test_invalid_numbers_line_maths_and_tolerance(app):
    c1 = auth_client(app, "creator1")
    po_id = api_post(c1, "/api/pos", {"po_number": "PO-2026-502"}).get_json()["id"]

    # Negative quantity & line math mismatch block submission
    api_patch(
        c1,
        f"/api/pos/{po_id}",
        {
            "po_number": "PO-2026-502",
            "po_date": "15-11-2026",
            "vendor_name": "XYZ Labs",
            "document_total": "500.00",
            "line_items": [
                {
                    "sku": "A1",
                    "description": "Serum",
                    "quantity": "-5",
                    "unit_price": "100.00",
                    "line_total": "500.00",
                }
            ],
        },
    )
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 400

    # Difference of ₹1.00 (100 paise) passes
    api_patch(
        c1,
        f"/api/pos/{po_id}",
        {
            "po_number": "PO-2026-502",
            "po_date": "15-11-2026",
            "vendor_name": "XYZ Labs",
            "document_total": "501.00",
            "line_items": [
                {
                    "sku": "A1",
                    "description": "Serum",
                    "quantity": "5",
                    "unit_price": "100.00",
                    "line_total": "500.00",
                }
            ],
        },
    )
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 200


def test_tolerance_boundary_101_paise_fails():
    rep = validate_purchase_order(
        po_number="PO-TOL-1",
        po_date=parse_date_to_iso("15-11-2026"),
        vendor_name="Vendor",
        document_total_paise=50101,
        line_items=[
            {
                "sku": "X",
                "description": "Item",
                "quantity": "5",
                "unit_price_paise": 10000,
                "line_total_paise": 50000,
            }
        ],
        check_duplicate_db=False,
    )
    assert rep.is_valid is False
    assert rep.totals_match is False


def test_line_item_maths_mismatch_blocks_validation():
    rep = validate_purchase_order(
        po_number="PO-LINE-1",
        po_date=parse_date_to_iso("15-11-2026"),
        vendor_name="Vendor",
        document_total_paise=50200,
        line_items=[
            {
                "sku": "X",
                "description": "Item",
                "quantity": "5",
                "unit_price_paise": 10000,
                "line_total_paise": 50200,
            }
        ],
        check_duplicate_db=False,
    )
    assert rep.is_valid is False
    assert rep.line_results[0].valid is False
    assert "Line math mismatch" in rep.line_results[0].errors[0]


def test_header_only_po_shows_line_items_not_checked(app):
    c1 = auth_client(app, "creator1")
    resp = api_post(
        c1,
        "/api/pos",
        {
            "po_number": "PO-2026-503",
            "po_date": "15-11-2026",
            "vendor_name": "Header Only Vendor",
            "document_total": "10000.00",
        },
    )
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["validation"]["line_items_checked"] is False
    assert body["validation"]["summary_label"] == "Line items not checked"
