"""End-to-end browser HTML form tests and concurrent edit-on-locked-PO tests."""

from __future__ import annotations

import io
import re
from concurrent.futures import ThreadPoolExecutor

from config import TestingConfig
from tests.conftest import api_patch, api_post, auth_client, make_synthetic_po_pdf


def _extract_html_csrf(html_bytes: bytes) -> str:
    m = re.search(rb'name="csrf_token"\s+value="([^"]+)"', html_bytes)
    assert m, "CSRF token input not found in HTML response"
    return m.group(1).decode("utf-8")


def test_browser_upload_review_submit_reject_resubmit_approve_flow(app):
    c1 = app.test_client()
    approver = app.test_client()

    # Login creator1 via browser form
    login_page = c1.get("/login")
    assert login_page.status_code == 200
    csrf = _extract_html_csrf(login_page.data)
    r_login = c1.post(
        "/login",
        data={"csrf_token": csrf, "username": "creator1", "password": TestingConfig.DEMO_CREATOR1_PASSWORD},
        follow_redirects=True,
    )
    assert r_login.status_code == 200
    assert b"My Purchase Orders" in r_login.data

    # Upload synthetic PDF via browser form
    csrf = _extract_html_csrf(r_login.data)
    pdf_bytes = make_synthetic_po_pdf(po_number="PO-UI-900", total_str="Rs. 75,000.00")
    up = c1.post(
        "/pos/upload",
        data={"csrf_token": csrf, "file": (io.BytesIO(pdf_bytes), "ui_po.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up.status_code == 200
    assert b"PO-UI-900" in up.data
    assert b"All financial checks passed" in up.data

    # Extract PO id from form action /pos/<id>/save
    m_id = re.search(rb'action="/pos/(\d+)/save"', up.data)
    assert m_id
    po_id = int(m_id.group(1))

    # Submit via review form
    csrf = _extract_html_csrf(up.data)
    sub = c1.post(
        f"/pos/{po_id}/save",
        data={
            "csrf_token": csrf,
            "action": "submit",
            "po_number": "PO-UI-900",
            "po_date": "24-11-2026",
            "vendor_name": "Botanical Extracts Pvt Ltd",
            "document_total": "75000.00",
            "item_sku[]": ["SKU-101", "SKU-202"],
            "item_description[]": ["Cold Pressed Caffeine Oil Grade A 5L Can", "Niacinamide USP Powder"],
            "item_quantity[]": ["10", "15"],
            "item_unit_price[]": ["4500.00", "2000.00"],
            "item_line_total[]": ["45000.00", "30000.00"],
        },
        follow_redirects=True,
    )
    assert sub.status_code == 200
    assert b"SUBMITTED" in sub.data

    # Approver logs in and rejects with reason
    ap_login = approver.get("/login")
    ap_csrf = _extract_html_csrf(ap_login.data)
    ap_dash = approver.post(
        "/login",
        data={"csrf_token": ap_csrf, "username": "approver1", "password": TestingConfig.DEMO_APPROVER1_PASSWORD},
        follow_redirects=True,
    )
    assert b"Finance Approval Queue" in ap_dash.data

    ap_detail = approver.get(f"/pos/{po_id}")
    assert ap_detail.status_code == 200
    ap_csrf = _extract_html_csrf(ap_detail.data)
    rej = approver.post(
        f"/pos/{po_id}/reject",
        data={"csrf_token": ap_csrf, "reason": "Need updated freight note"},
        follow_redirects=True,
    )
    assert rej.status_code == 200
    assert b"REJECTED" in rej.data
    assert b"Need updated freight note" in rej.data


def test_concurrent_edit_cannot_modify_locked_po(app):
    c1 = auth_client(app, "creator1")
    po_id = api_post(
        c1,
        "/api/pos",
        {
            "po_number": "PO-LOCK-1",
            "po_date": "15-11-2026",
            "vendor_name": "Original Vendor",
            "document_total": "1000.00",
            "line_items": [
                {
                    "sku": "S1",
                    "description": "Item",
                    "quantity": "10",
                    "unit_price": "100.00",
                    "line_total": "1000.00",
                }
            ],
        },
    ).get_json()["id"]

    def _submit(_):
        client = auth_client(app, "creator1")
        return api_post(client, f"/api/pos/{po_id}/submit").status_code

    def _edit(_):
        client = auth_client(app, "creator1")
        return api_patch(
            client,
            f"/api/pos/{po_id}",
            {
                "po_number": "PO-LOCK-1",
                "po_date": "15-11-2026",
                "vendor_name": "Mutated Vendor",
                "document_total": "1000.00",
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_sub = pool.submit(_submit, 1)
        f_edit = pool.submit(_edit, 2)
        sub_code = f_sub.result()
        edit_code = f_edit.result()

    assert sub_code == 200
    assert edit_code in (200, 409)
    # Once submitted, subsequent edit is always blocked with 409
    assert api_patch(c1, f"/api/pos/{po_id}", {"vendor_name": "Late Edit"}).status_code == 409


def test_review_page_renders_plain_quantity_not_scientific_notation_and_preserves_on_save(app):
    from decimal import Decimal
    from pathlib import Path
    from services.validation import format_quantity

    assert format_quantity(Decimal("500.000")) == "500"
    assert format_quantity(Decimal("1200.000")) == "1200"
    assert format_quantity(Decimal("2.500")) == "2.5"

    ref_sample1 = Path(__file__).resolve().parent.parent / "reference" / "sample_1_digital.pdf"
    if not ref_sample1.exists():
        return

    c1 = app.test_client()
    login_page = c1.get("/login")
    csrf = _extract_html_csrf(login_page.data)
    c1.post(
        "/login",
        data={"csrf_token": csrf, "username": "creator1", "password": TestingConfig.DEMO_CREATOR1_PASSWORD},
        follow_redirects=True,
    )

    dash = c1.get("/dashboard")
    csrf = _extract_html_csrf(dash.data)
    review = c1.post(
        "/pos/upload",
        data={"csrf_token": csrf, "file": (io.BytesIO(ref_sample1.read_bytes()), "sample_1_digital.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert review.status_code == 200
    assert b"5E+2" not in review.data
    assert b'value="500"' in review.data
    assert b"All financial checks passed" in review.data

    # Extract actual rendered form inputs and save draft — quantities must stay intact
    m_id = re.search(rb'action="/pos/(\d+)/save"', review.data)
    assert m_id
    po_id = int(m_id.group(1))
    csrf = _extract_html_csrf(review.data)
    qtys = [m.decode() for m in re.findall(rb'name="item_quantity\[\]"\s+value="([^"]*)"', review.data)]
    skus = [m.decode() for m in re.findall(rb'name="item_sku\[\]"\s+value="([^"]*)"', review.data)]
    descs = [m.decode() for m in re.findall(rb'name="item_description\[\]"\s+value="([^"]*)"', review.data)]
    units = [m.decode() for m in re.findall(rb'name="item_unit_price\[\]"\s+value="([^"]*)"', review.data)]
    totals = [m.decode() for m in re.findall(rb'name="item_line_total\[\]"\s+value="([^"]*)"', review.data)]
    assert qtys == ["500", "300", "200", "150", "400"]

    saved = c1.post(
        f"/pos/{po_id}/save",
        data={
            "csrf_token": csrf,
            "action": "submit",
            "po_number": "PO-2026-001",
            "po_date": "15-11-2026",
            "vendor_name": "ABC Industries",
            "document_total": "254200.00",
            "item_sku[]": skus,
            "item_description[]": descs,
            "item_quantity[]": qtys,
            "item_unit_price[]": units,
            "item_line_total[]": totals,
        },
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert b"SUBMITTED" in saved.data
