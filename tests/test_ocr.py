"""Tests for Stage 1 PyMuPDF -> Stage 2 NVIDIA Nemotron OCR -> Stage 3 Manual Entry pipeline."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pymupdf
import pytest
from sqlalchemy import func, select

from models import PurchaseOrder, db
from services import ocr_service
from services.pdf_parser import PDFUploadError, extract_po_with_nvidia_ocr, parse_po_pdf
from services.validation import validate_purchase_order
from tests.conftest import api_patch, api_post, api_upload, auth_client

REF_DIR = Path(__file__).resolve().parent.parent / "reference"


def _build_sample_4_nvidia_detections(*, total_override: str = "1,91,400.00", po_num: str = "PO-2026-005"):
    """Construct realistic normalized NVIDIA Nemotron OCR word detections matching Sample 4 layout."""
    # Normalized coordinates on A4 (0..1 x, 0..1 y); aligned cleanly to PDF parser column geometry
    tokens: list[tuple[float, float, float, float, str]] = [
        # Title & header row 1
        (0.08, 0.06, 0.14, 0.08, "PEP"),
        (0.15, 0.06, 0.24, 0.08, "BRANDS"),
        (0.62, 0.06, 0.74, 0.08, "PURCHASE"),
        (0.75, 0.06, 0.84, 0.08, "ORDER"),
        # Labels row 2
        (0.08, 0.12, 0.26, 0.135, "Purchase Order No."),
        (0.42, 0.12, 0.54, 0.135, "Order Date"),
        (0.72, 0.12, 0.84, 0.135, "Currency"),
        # Values row 3
        (0.08, 0.145, 0.23, 0.16, po_num),
        (0.42, 0.145, 0.54, 0.16, "22/11/2026"),
        (0.72, 0.145, 0.83, 0.16, "INR (Rs.)"),
        # Supplier row 4 & 5
        (0.08, 0.20, 0.20, 0.215, "SUPPLIER"),
        (0.55, 0.20, 0.69, 0.215, "DELIVER TO"),
        (0.08, 0.225, 0.30, 0.24, "Green Leaf Naturals"),
        (0.55, 0.225, 0.86, 0.24, "PEP Brands - Bhiwandi Warehouse"),
        # Table header
        (0.07, 0.32, 0.10, 0.335, "Sr."),
        (0.13, 0.32, 0.22, 0.335, "Item Code"),
        (0.27, 0.32, 0.45, 0.335, "Item Description"),
        (0.58, 0.32, 0.62, 0.335, "Qty"),
        (0.68, 0.32, 0.78, 0.335, "Rate (Rs.)"),
        (0.82, 0.32, 0.93, 0.335, "Amount (Rs.)"),
        # Line 1
        (0.07, 0.36, 0.09, 0.375, "1"),
        (0.13, 0.36, 0.21, 0.375, "HY-305"),
        (0.27, 0.36, 0.54, 0.375, "Niacinamide Face Toner 150ml"),
        (0.58, 0.36, 0.62, 0.375, "600"),
        (0.69, 0.36, 0.76, 0.375, "88.00"),
        (0.83, 0.36, 0.92, 0.375, "52,800.00"),
        # Line 2
        (0.07, 0.40, 0.09, 0.415, "2"),
        (0.13, 0.40, 0.21, 0.415, "HY-311"),
        (0.27, 0.40, 0.51, 0.415, "Ceramide Moisturiser 50g"),
        (0.58, 0.40, 0.62, 0.415, "450"),
        (0.69, 0.40, 0.77, 0.415, "132.00"),
        (0.83, 0.40, 0.92, 0.415, "59,400.00"),
        # Line 3
        (0.07, 0.44, 0.09, 0.455, "3"),
        (0.13, 0.44, 0.21, 0.455, "MC-042"),
        (0.27, 0.44, 0.49, 0.455, "Coffee Lip Balm 4.5g"),
        (0.58, 0.44, 0.63, 0.455, "1,200"),
        (0.69, 0.44, 0.76, 0.455, "28.50"),
        (0.83, 0.44, 0.92, 0.455, "34,200.00"),
        # Line 4
        (0.07, 0.48, 0.09, 0.495, "4"),
        (0.13, 0.48, 0.21, 0.495, "HY-320"),
        (0.27, 0.48, 0.52, 0.495, "Hyaluronic Sheet Mask 25ml"),
        (0.58, 0.48, 0.63, 0.495, "1,000"),
        (0.69, 0.48, 0.76, 0.495, "45.00"),
        (0.83, 0.48, 0.92, 0.495, "45,000.00"),
        # Grand Total footer
        (0.65, 0.56, 0.78, 0.58, "Grand Total"),
        (0.82, 0.56, 0.93, 0.58, f"Rs. {total_override}"),
    ]
    return {
        "model": "nvidia/nemotron-ocr-v2",
        "data": [
            {
                "index": 0,
                "text_detections": [
                    {
                        "text": text,
                        "confidence": 0.98,
                        "bounding_box": [x0, y0, x1, y1],
                    }
                    for x0, y0, x1, y1, text in tokens
                ],
            }
        ],
    }


def _build_sample_4_vlm_json(*, total_override: float = 191400.00, po_num: str = "PO-2026-005") -> dict:
    """Build strict OpenAI-compatible NVIDIA VLM JSON response matching MASTER_PO_OCR_PROMPT."""
    po_json = {
        "po_number": po_num,
        "po_date": "22-11-2026",
        "vendor_name": "Green Leaf Naturals",
        "document_total": total_override,
        "line_items": [
            {
                "sku": "HY-305",
                "item_name": "Niacinamide Face Toner 150ml",
                "count": 600,
                "unit_price": 88.00,
                "line_total": 52800.00,
            },
            {
                "sku": "HY-311",
                "item_name": "Ceramide Moisturiser 50g",
                "count": 450,
                "unit_price": 132.00,
                "line_total": 59400.00,
            },
            {
                "sku": "MC-042",
                "item_name": "Coffee Lip Balm 4.5g",
                "count": 1200,
                "unit_price": 28.50,
                "line_total": 34200.00,
            },
            {
                "sku": "HY-320",
                "item_name": "Hyaluronic Sheet Mask 25ml",
                "count": 1000,
                "unit_price": 45.00,
                "line_total": 45000.00,
            },
        ],
    }
    return {
        "model": ocr_service.DEFAULT_NVIDIA_VLM_MODEL,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": json.dumps(po_json),
                },
            }
        ],
    }


def _patch_fake_nvidia_client(
    monkeypatch,
    *,
    status_code: int = 200,
    payload: dict | None = None,
    cv_payload: dict | None = None,
    vlm_status_code: int | None = None,
    exc: Exception | None = None,
    capture: list | None = None,
):
    class FakeResp:
        def __init__(self, code: int, body: dict | None):
            self.status_code = code
            self._body = body

        def json(self):
            if self._body is None:
                raise ValueError("Invalid JSON")
            return self._body

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None, **kwargs):
            if capture is not None:
                capture.append({"url": url, "headers": headers, "json": json})
            if exc is not None:
                raise exc
            if url == ocr_service.NVIDIA_OCR_ENDPOINT and cv_payload is not None:
                return FakeResp(status_code, cv_payload)
            if url == ocr_service.NVIDIA_VLM_ENDPOINT and vlm_status_code is not None:
                return FakeResp(vlm_status_code, payload)
            return FakeResp(status_code, payload)

    monkeypatch.setattr(httpx, "Client", FakeClient)


def test_digital_samples_never_trigger_nvidia_ocr(app, monkeypatch):
    if not (REF_DIR / "sample_1_digital.pdf").exists():
        return

    app.config["NVIDIA_OCR_ENABLED"] = True
    app.config["NVIDIA_API_KEY"] = "nvapi-secret-test-key"

    calls: list = []

    def _forbidden_ocr(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("NVIDIA OCR must NEVER be called for readable digital PDFs")

    monkeypatch.setattr(ocr_service, "run_nvidia_ocr_on_document", _forbidden_ocr)

    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")

    # Sample 1: readable digital PDF -> text_layer only
    r1 = api_upload(c1, "/api/pos/upload", (REF_DIR / "sample_1_digital.pdf").read_bytes(), "sample_1_digital.pdf")
    assert r1.status_code == 201
    d1 = r1.get_json()
    assert d1["extraction_method"] == "text_layer"
    assert d1["po_number"] == "PO-2026-001"

    # Explicit /ocr call on readable digital PO must also refuse Stage 2 OCR
    ocr_on_digital = api_post(c1, f"/api/pos/{d1['id']}/ocr", {"consent": True})
    assert ocr_on_digital.status_code == 400
    assert "readable digital text layer" in ocr_on_digital.get_json()["error"].lower()

    # Sample 2: mismatch digital PDF -> text_layer only, discrepancy flagged, OCR not called
    r2 = api_upload(c1, "/api/pos/upload", (REF_DIR / "sample_2_mismatch.pdf").read_bytes(), "sample_2_mismatch.pdf")
    assert r2.status_code == 201
    assert r2.get_json()["extraction_method"] == "text_layer"

    # Sample 3: duplicate PO -> 409 immediately via PyMuPDF, OCR not called
    r3 = api_upload(c2, "/api/pos/upload", (REF_DIR / "sample_3_resent.pdf").read_bytes(), "sample_3_resent.pdf")
    assert r3.status_code == 409

    # Upload Sample 4: must NOT auto-send to NVIDIA OCR without explicit consent!
    r4 = api_upload(c2, "/api/pos/upload", (REF_DIR / "sample_4_garbled.pdf").read_bytes(), "sample_4_garbled.pdf")
    assert r4.status_code == 201
    d4 = r4.get_json()
    assert d4["extraction_method"] == "manual"
    assert d4["line_items"] == []

    # Calling /ocr without consent=True must be rejected without calling NVIDIA
    no_consent = api_post(c2, f"/api/pos/{d4['id']}/ocr", {"consent": False})
    assert no_consent.status_code == 400
    assert "consent" in no_consent.get_json()["error"].lower()
    assert calls == []


def test_sample_4_consented_nvidia_vlm_master_prompt_and_post_ocr_edit(app, monkeypatch):
    if not (REF_DIR / "sample_4_garbled.pdf").exists():
        return

    app.config["NVIDIA_OCR_ENABLED"] = True
    app.config["NVIDIA_API_KEY"] = "nvapi-secret-test-key"
    app.config["NVIDIA_OCR_TIMEOUT_SECONDS"] = 20.0

    captured: list = []
    _patch_fake_nvidia_client(
        monkeypatch,
        status_code=200,
        payload=_build_sample_4_vlm_json(),
        capture=captured,
    )

    c2 = auth_client(app, "creator2")
    a1 = auth_client(app, "approver1")

    up = api_upload(c2, "/api/pos/upload", (REF_DIR / "sample_4_garbled.pdf").read_bytes(), "sample_4_garbled.pdf")
    assert up.status_code == 201
    po_id = up.get_json()["id"]
    assert up.get_json()["extraction_method"] == "manual"
    assert len(captured) == 0

    ocr_resp = api_post(c2, f"/api/pos/{po_id}/ocr", {"consent": True})
    assert ocr_resp.status_code == 200
    data = ocr_resp.get_json()

    assert len(captured) == 1
    assert captured[0]["url"] == ocr_service.NVIDIA_VLM_ENDPOINT
    assert captured[0]["headers"]["Authorization"] == "Bearer nvapi-secret-test-key"
    assert captured[0]["json"]["model"] == ocr_service.DEFAULT_NVIDIA_VLM_MODEL
    assert "response_format" not in captured[0]["json"]
    system_prompt = captured[0]["json"]["messages"][0]["content"]
    assert "item_name" in system_prompt and "count" in system_prompt
    user_parts = captured[0]["json"]["messages"][1]["content"]
    img_urls = [p["image_url"]["url"] for p in user_parts if p.get("type") == "image_url"]
    assert img_urls and img_urls[0].startswith("data:image/jpeg;base64,")
    assert len(img_urls[0].split(",", 1)[1]) <= ocr_service.MAX_BASE64_BYTES_PER_PAGE

    assert data["ocr_succeeded"] is True
    assert data["extraction_method"] == "nvidia_ocr"
    assert data["extraction_method_label"] == "AI OCR — NVIDIA Nemotron"
    assert data["ocr_json"]["line_items"][0]["item_name"] == "Niacinamide Face Toner 150ml"
    assert data["ocr_json"]["line_items"][0]["count"] == 600.0
    assert data["extracted_json"]["line_items"][2]["item_name"] == "Coffee Lip Balm 4.5g"
    assert data["extracted_json"]["line_items"][2]["count"] == 1200.0
    assert data["po_number"] == "PO-2026-005"
    assert data["po_date"] == "2026-11-22"
    assert data["vendor_name"] == "Green Leaf Naturals"
    assert data["document_total_paise"] == 19140000
    assert len(data["line_items"]) == 4
    assert data["validation"]["is_valid"] is True

    # Ensure API key never leaks anywhere in serialized response
    assert "nvapi-secret-test-key" not in str(data)

    # Creator MUST still be able to edit item names & counts even AFTER OCR scanning!
    edited = api_patch(
        c2,
        f"/api/pos/{po_id}",
        {
            "po_number": "PO-2026-005",
            "po_date": "22-11-2026",
            "vendor_name": "Green Leaf Naturals Pvt Ltd",
            "document_total": "191400.00",
            "line_items": [
                {"sku": "HY-305", "description": "Niacinamide Face Toner 150ml (Batch B)", "quantity": "600", "unit_price": "88.00", "line_total": "52800.00"},
                {"sku": "HY-311", "description": "Ceramide Moisturiser 50g", "quantity": "450", "unit_price": "132.00", "line_total": "59400.00"},
                {"sku": "MC-042", "description": "Coffee Lip Balm 4.5g", "quantity": "1200", "unit_price": "28.50", "line_total": "34200.00"},
                {"sku": "HY-320", "description": "Hyaluronic Sheet Mask 25ml", "quantity": "1000", "unit_price": "45.00", "line_total": "45000.00"},
            ],
        },
    )
    assert edited.status_code == 200
    edited_data = edited.get_json()
    assert edited_data["permissions"]["can_edit"] is True
    assert edited_data["vendor_name"] == "Green Leaf Naturals Pvt Ltd"
    assert edited_data["extracted_json"]["line_items"][0]["item_name"] == "Niacinamide Face Toner 150ml (Batch B)"
    assert edited_data["extracted_json"]["line_items"][0]["count"] == 600.0

    # Submit and approve end-to-end
    sub = api_post(c2, f"/api/pos/{po_id}/submit", {"remark": "Verified after NVIDIA OCR & manual edit"})
    assert sub.status_code == 200
    assert sub.get_json()["status"] == "SUBMITTED"

    # Creator gets 409 lock calling OCR after submit; approver can approve cleanly
    assert api_post(c2, f"/api/pos/{po_id}/ocr", {"consent": True}).status_code == 409
    app_resp = api_post(a1, f"/api/pos/{po_id}/approve", {"remark": "Approved"})
    assert app_resp.status_code == 200
    assert app_resp.get_json()["status"] == "APPROVED"


def test_sample_4_cv_ocr_fallback_and_manual_to_ocr_reedit(app, monkeypatch):
    if not (REF_DIR / "sample_4_garbled.pdf").exists():
        return

    app.config["NVIDIA_OCR_ENABLED"] = True
    app.config["NVIDIA_API_KEY"] = "nvapi-secret-test-key"

    captured: list = []
    # Simulate VLM endpoint returning 404 -> automatic Stage 2B Nemotron OCR v2 CV fallback
    _patch_fake_nvidia_client(
        monkeypatch,
        status_code=200,
        vlm_status_code=404,
        payload={"detail": "VLM not found"},
        cv_payload=_build_sample_4_nvidia_detections(),
        capture=captured,
    )

    c2 = auth_client(app, "creator2")
    up = api_upload(c2, "/api/pos/upload", (REF_DIR / "sample_4_garbled.pdf").read_bytes(), "sample_4_garbled.pdf")
    po_id = up.get_json()["id"]

    # Creator manually enters partial item count first, then decides to scan via NVIDIA OCR
    manual_edit = api_patch(
        c2,
        f"/api/pos/{po_id}",
        {
            "po_number": "PO-TEMP-1",
            "po_date": "22-11-2026",
            "vendor_name": "Temp Vendor",
            "document_total": "100.00",
            "line_items": [
                {"sku": "TMP-1", "description": "Manual Item", "quantity": "1", "unit_price": "100.00", "line_total": "100.00"}
            ],
        },
    )
    assert manual_edit.status_code == 200
    assert manual_edit.get_json()["permissions"]["can_edit"] is True

    ocr_resp = api_post(c2, f"/api/pos/{po_id}/ocr", {"consent": True})
    assert ocr_resp.status_code == 200
    data = ocr_resp.get_json()
    assert len(captured) == 3
    assert captured[0]["url"] == ocr_service.NVIDIA_VLM_ENDPOINT
    assert captured[1]["url"] == ocr_service.NVIDIA_VLM_ENDPOINT
    assert captured[2]["url"] == ocr_service.NVIDIA_OCR_ENDPOINT
    assert data["extraction_method"] == "nvidia_ocr"
    assert data["po_number"] == "PO-2026-005"
    assert len(data["line_items"]) == 4
    assert data["permissions"]["can_edit"] is True


def test_nvidia_ocr_output_subject_to_math_and_duplicate_validation(app, monkeypatch):
    if not (REF_DIR / "sample_4_garbled.pdf").exists():
        return

    app.config["NVIDIA_OCR_ENABLED"] = True
    app.config["NVIDIA_API_KEY"] = "nvapi-secret-test-key"

    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")

    # Existing digital PO PO-2026-001 from creator1
    r1 = api_upload(c1, "/api/pos/upload", (REF_DIR / "sample_1_digital.pdf").read_bytes(), "sample_1_digital.pdf")
    assert r1.status_code == 201

    # creator2 uploads Sample 4
    r4 = api_upload(c2, "/api/pos/upload", (REF_DIR / "sample_4_garbled.pdf").read_bytes(), "sample_4_garbled.pdf")
    assert r4.status_code == 201
    po_id = r4.get_json()["id"]

    # Case A: NVIDIA OCR returns duplicate PO number -> blocked with 409 without leaking creator1 identity
    _patch_fake_nvidia_client(
        monkeypatch,
        status_code=200,
        payload=_build_sample_4_nvidia_detections(po_num="PO-2026-001"),
    )
    dup_resp = api_post(c2, f"/api/pos/{po_id}/ocr", {"consent": True})
    assert dup_resp.status_code == 409
    err_msg = dup_resp.get_json()["error"]
    assert "already exists" in err_msg.lower()
    assert "creator1" not in err_msg.lower()

    # Case B: NVIDIA VLM JSON misreads Grand Total -> saved with mismatch flagged, submit blocked with 400
    _patch_fake_nvidia_client(
        monkeypatch,
        status_code=200,
        payload=_build_sample_4_vlm_json(total_override=199400.00, po_num="PO-2026-005"),
    )
    mis_resp = api_post(c2, f"/api/pos/{po_id}/ocr", {"consent": True})
    assert mis_resp.status_code == 200
    mis_data = mis_resp.get_json()
    assert mis_data["extraction_method"] == "nvidia_ocr"
    assert mis_data["validation"]["is_valid"] is False
    assert mis_data["validation"]["discrepancy_paise"] == 800000
    assert api_post(c2, f"/api/pos/{po_id}/submit").status_code == 400


@pytest.mark.parametrize(
    "scenario,enabled,api_key,status_code,payload,exc",
    [
        ("disabled", False, "nvapi-key", 200, None, None),
        ("missing_key", True, "", 200, None, None),
        ("timeout", True, "nvapi-key", 200, None, httpx.ReadTimeout("Timed out")),
        ("quota_429", True, "nvapi-key", 429, {"detail": "Too many requests"}, None),
        ("server_502", True, "nvapi-key", 502, {"detail": "Upstream error"}, None),
        (
            "unusable_garbled_output",
            True,
            "nvapi-key",
            200,
            {"data": [{"index": 0, "text_detections": [{"text": "??? !!!", "bounding_box": [0.1, 0.1, 0.2, 0.2]}]}]},
            None,
        ),
    ],
)
def test_nvidia_ocr_failures_fall_back_safely_to_manual(
    app, monkeypatch, scenario, enabled, api_key, status_code, payload, exc
):
    if not (REF_DIR / "sample_4_garbled.pdf").exists():
        return

    app.config["NVIDIA_OCR_ENABLED"] = enabled
    app.config["NVIDIA_API_KEY"] = api_key
    _patch_fake_nvidia_client(monkeypatch, status_code=status_code, payload=payload, exc=exc)

    c2 = auth_client(app, "creator2")
    up = api_upload(c2, "/api/pos/upload", (REF_DIR / "sample_4_garbled.pdf").read_bytes(), "sample_4_garbled.pdf")
    assert up.status_code == 201
    po_id = up.get_json()["id"]

    res = api_post(c2, f"/api/pos/{po_id}/ocr", {"consent": True})
    assert res.status_code == 200
    data = res.get_json()
    assert data["ocr_succeeded"] is False
    assert data["fallback_to_manual"] is True
    assert data["extraction_method"] == "manual"
    assert data["has_pdf"] is True
    assert data.get("notice")
    assert c2.get(f"/api/pos/{po_id}/pdf").status_code == 200


def test_nvidia_ocr_auth_and_invalid_pdf_guards(app, monkeypatch):
    if not (REF_DIR / "sample_4_garbled.pdf").exists():
        return

    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")
    a1 = auth_client(app, "approver1")

    r4 = api_upload(c2, "/api/pos/upload", (REF_DIR / "sample_4_garbled.pdf").read_bytes(), "sample_4_garbled.pdf")
    po_id = r4.get_json()["id"]

    # Another creator and approver cannot trigger OCR on creator2's private DRAFT PO
    assert api_post(c1, f"/api/pos/{po_id}/ocr", {"consent": True}).status_code == 404
    assert api_post(a1, f"/api/pos/{po_id}/ocr", {"consent": True}).status_code in (403, 404)

    # Direct call on invalid PDF bytes never runs OCR and raises PDFUploadError
    called = False

    def _spy(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("Should not reach OCR")

    monkeypatch.setattr(ocr_service, "run_nvidia_ocr_on_document", _spy)
    with pytest.raises(PDFUploadError):
        extract_po_with_nvidia_ocr(b"not a pdf", api_key="nvapi-key", enabled=True)
    assert called is False
    assert parse_po_pdf((REF_DIR / "sample_4_garbled.pdf").read_bytes()).extraction_method == "manual"
    with app.app_context():
        assert db.session.execute(select(func.count(PurchaseOrder.id))).scalar_one() == 1


def _make_hard_unstructured_po_pdf() -> bytes:
    """Create a multi-column non-standard PO layout (like external GitHub PO samples) where PyMuPDF misses items/totals."""
    doc = pymupdf.open()
    pg = doc.new_page()
    lines = [
        "PURCHASE BY / ULTIMATE CONSIGNEE",
        "VENDOR: Company A Inc.",
        "IDx   Item No.   Variant Code Description   Qty   Unit Cost   Amount",
        "1   RB5345   Red Blue 12-18 mths   15   4.70   70.50",
        "2   RB448    Red Blue 18-24 mths   25   4.70   117.50",
        "Total Units 40   Carriage 0.00   Tax 0.00   188.00",
    ]
    y = 70
    for line in lines:
        pg.insert_text((50, y), line, fontsize=11)
        y += 22
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_scanned_image_only_po_pdf() -> bytes:
    """Create a genuine rasterized image-only PDF (zero PyMuPDF text layer) for hard OCR testing."""
    src = pymupdf.open()
    pg = src.new_page()
    pg.insert_text((50, 70), "PEP BRANDS PURCHASE ORDER  PO-SCAN-901", fontsize=14)
    pg.insert_text((50, 100), "Vendor: Himalayan Oils Ltd   Date: 25-11-2026", fontsize=11)
    pg.insert_text((50, 140), "Item: Organic Rosemary Oil 1L   Count: 10   Rate: 1200   Total: 12000.00", fontsize=11)
    pix = pg.get_pixmap(dpi=140)
    jpeg_bytes = pix.tobytes("jpeg", jpg_quality=80)
    src.close()

    scanned = pymupdf.open()
    spg = scanned.new_page(width=595, height=842)
    spg.insert_image(spg.rect, stream=jpeg_bytes)
    raw = scanned.tobytes()
    scanned.close()
    return raw


def test_hard_layout_and_scanned_image_pos_recover_via_nvidia_ocr(app, monkeypatch):
    app.config["NVIDIA_OCR_ENABLED"] = True
    app.config["NVIDIA_API_KEY"] = "nvapi-secret-test-key"

    # Case 1: Hard complex layout digital PO where PyMuPDF misses PO # / total / table rows
    hard_pdf = _make_hard_unstructured_po_pdf()
    p1 = parse_po_pdf(hard_pdf)
    assert p1.is_readable is True
    assert p1.po_number is None or p1.document_total_paise is None or len(p1.line_items) == 0

    hard_vlm_json = {
        "model": ocr_service.DEFAULT_NVIDIA_VLM_MODEL,
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "po_number": "PO-EXT-201",
                            "po_date": "25-11-2026",
                            "vendor_name": "Company A Inc.",
                            "document_total": 188.00,
                            "line_items": [
                                {"sku": "RB5345", "item_name": "Red Blue 12-18 mths", "count": 15, "unit_price": 4.70, "line_total": 70.50},
                                {"sku": "RB448", "item_name": "Red Blue 18-24 mths", "count": 25, "unit_price": 4.70, "line_total": 117.50},
                            ],
                        }
                    )
                }
            }
        ],
    }
    captured: list = []
    _patch_fake_nvidia_client(monkeypatch, status_code=200, payload=hard_vlm_json, capture=captured)

    c1 = auth_client(app, "creator1")
    up1 = api_upload(c1, "/api/pos/upload", hard_pdf, "github_po_sample.pdf")
    assert up1.status_code == 201
    assert len(captured) == 0  # Upload never calls NVIDIA externally without consent

    po_hard_id = up1.get_json()["id"]
    ocr1 = api_post(c1, f"/api/pos/{po_hard_id}/ocr", {"consent": True})
    assert ocr1.status_code == 200
    d1 = ocr1.get_json()
    assert d1["extraction_method"] == "nvidia_ocr"
    assert d1["po_number"] == "PO-EXT-201"
    assert d1["document_total_paise"] == 18800
    assert d1["validation"]["is_valid"] is True
    assert d1["extracted_json"]["line_items"][1]["count"] == 25.0

    # Case 2: Pure rasterized scanned-image PO (0 characters in text layer)
    scan_pdf = _make_scanned_image_only_po_pdf()
    p2 = parse_po_pdf(scan_pdf)
    assert p2.is_readable is False
    assert p2.extraction_method == "manual"

    scan_vlm_json = {
        "model": ocr_service.DEFAULT_NVIDIA_VLM_MODEL,
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "po_number": "PO-SCAN-901",
                            "po_date": "25-11-2026",
                            "vendor_name": "Himalayan Oils Ltd",
                            "document_total": 12000.00,
                            "line_items": [
                                {"sku": None, "item_name": "Organic Rosemary Oil 1L", "count": 10, "unit_price": 1200.00, "line_total": 12000.00},
                            ],
                        }
                    )
                }
            }
        ],
    }
    _patch_fake_nvidia_client(monkeypatch, status_code=200, payload=scan_vlm_json, capture=captured)
    up2 = api_upload(c1, "/api/pos/upload", scan_pdf, "scanned_po.pdf")
    assert up2.status_code == 201
    po_scan_id = up2.get_json()["id"]
    ocr2 = api_post(c1, f"/api/pos/{po_scan_id}/ocr", {"consent": True})
    assert ocr2.status_code == 200
    d2 = ocr2.get_json()
    assert d2["po_number"] == "PO-SCAN-901"
    assert d2["validation"]["is_valid"] is True
    assert d2["permissions"]["can_edit"] is True
