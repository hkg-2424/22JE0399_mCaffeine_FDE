"""PDF upload security, sample acceptance, and synthetic parser tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import api_patch, api_post, api_upload, auth_client, make_synthetic_po_pdf

REF_DIR = Path(__file__).resolve().parent.parent / "reference"


def test_invalid_and_oversized_uploads_rejected(app):
    c1 = auth_client(app, "creator1")

    # Non-PDF bytes disguised as .pdf
    bad = api_upload(c1, "/api/pos/upload", b"not a pdf at all", "fake.pdf")
    assert bad.status_code == 400

    # Oversized > 5 MB
    big = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 50))
    too_big = api_upload(c1, "/api/pos/upload", big, "huge.pdf")
    assert too_big.status_code in (400, 413)


def test_synthetic_boxed_grid_and_wrapped_description_extraction(app):
    c1 = auth_client(app, "creator1")
    pdf_bytes = make_synthetic_po_pdf(
        po_label="Purchase Order No.",
        po_number="PO-2026-777",
        date_label="Order Date",
        po_date_str="24 Nov 2026",
        vendor_label="Supplier",
        vendor_name="Himalayan Actives Co",
        total_label="Grand Total",
        total_str="Rs. 75,000.00",
        boxed_header=True,
        include_sr_col=True,
    )
    resp = api_upload(c1, "/api/pos/upload", pdf_bytes, "synthetic.pdf")
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["po_number"] == "PO-2026-777"
    assert data["po_date"] == "2026-11-24"
    assert data["vendor_name"] == "Himalayan Actives Co"
    assert data["document_total_paise"] == 7500000
    assert data["extraction_method"] == "text_layer"
    assert len(data["line_items"]) == 2
    assert "Grade A 5L Can" in data["line_items"][0]["description"]
    assert data["validation"]["is_valid"] is True


@pytest.mark.skipif(not (REF_DIR / "sample_1_digital.pdf").exists(), reason="Reference PDFs not present")
def test_all_four_reference_sample_pdfs(app):
    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")

    # 1. sample_1_digital.pdf
    s1_bytes = (REF_DIR / "sample_1_digital.pdf").read_bytes()
    r1 = api_upload(c1, "/api/pos/upload", s1_bytes, "sample_1_digital.pdf")
    assert r1.status_code == 201
    d1 = r1.get_json()
    assert d1["po_number"] == "PO-2026-001"
    assert d1["po_date"] == "2026-11-15"
    assert d1["vendor_name"] == "ABC Industries"
    assert d1["document_total_paise"] == 25420000
    assert len(d1["line_items"]) == 5
    assert "and Walnut Shell 250g" in d1["line_items"][3]["description"]
    assert d1["validation"]["is_valid"] is True
    assert api_post(c1, f"/api/pos/{d1['id']}/submit").status_code == 200

    # 2. sample_2_mismatch.pdf
    s2_bytes = (REF_DIR / "sample_2_mismatch.pdf").read_bytes()
    r2 = api_upload(c1, "/api/pos/upload", s2_bytes, "sample_2_mismatch.pdf")
    assert r2.status_code == 201
    d2 = r2.get_json()
    assert d2["po_number"] == "PO-2026-003"
    assert d2["po_date"] == "2026-11-20"
    assert d2["vendor_name"] == "XYZ Cosmetics LLP"
    assert d2["document_total_paise"] == 14250000
    assert d2["validation"]["calculated_total_paise"] == 12450000
    assert d2["validation"]["discrepancy_paise"] == 1800000
    assert d2["validation"]["is_valid"] is False
    # Blocked until corrected
    assert api_post(c1, f"/api/pos/{d2['id']}/submit").status_code == 400

    # 3. sample_3_resent.pdf (uploaded by creator2 -> rejected as duplicate)
    s3_bytes = (REF_DIR / "sample_3_resent.pdf").read_bytes()
    r3 = api_upload(c2, "/api/pos/upload", s3_bytes, "sample_3_resent.pdf")
    assert r3.status_code == 409
    assert "already exists" in r3.get_json()["error"].lower()

    # 4. sample_4_garbled.pdf -> manual entry fallback, no garbage fields
    s4_bytes = (REF_DIR / "sample_4_garbled.pdf").read_bytes()
    r4 = api_upload(c2, "/api/pos/upload", s4_bytes, "sample_4_garbled.pdf")
    assert r4.status_code == 201
    d4 = r4.get_json()
    assert d4["extraction_method"] == "manual"
    assert d4["po_number"] is None
    assert d4["vendor_name"] is None
    assert d4["line_items"] == []
    assert "garbled" in d4.get("notice", "").lower() or "manual" in d4.get("notice", "").lower()
    # Original PDF is retained and accessible to creator2
    pdf_dl = c2.get(f"/api/pos/{d4['id']}/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.data.startswith(b"%PDF-")

    # creator2 can manually fill and submit sample 4
    upd = api_patch(
        c2,
        f"/api/pos/{d4['id']}",
        {
            "po_number": "PO-2026-005",
            "po_date": "22-11-2026",
            "vendor_name": "Green Leaf Naturals",
            "document_total": "191400.00",
            "line_items": [
                {"sku": "HY-305", "description": "Niacinamide Face Toner 150ml", "quantity": "600", "unit_price": "88.00", "line_total": "52800.00"},
                {"sku": "HY-311", "description": "Ceramide Moisturiser 50g", "quantity": "450", "unit_price": "132.00", "line_total": "59400.00"},
                {"sku": "MC-042", "description": "Coffee Lip Balm 4.5g", "quantity": "1200", "unit_price": "28.50", "line_total": "34200.00"},
                {"sku": "HY-320", "description": "Hyaluronic Sheet Mask 25ml", "quantity": "1000", "unit_price": "45.00", "line_total": "45000.00"},
            ],
        },
    )
    assert upd.status_code == 200
    assert api_post(c2, f"/api/pos/{d4['id']}/submit").status_code == 200
