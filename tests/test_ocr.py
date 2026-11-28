"""Tests for optional lightweight OCR extraction, fallback, and financial validation."""

from __future__ import annotations

from pathlib import Path

import httpx

from services.pdf_parser import parse_po_pdf
from services.validation import validate_purchase_order

REF_DIR = Path(__file__).resolve().parent.parent / "reference"

SAMPLE_4_OCR_TAB_TEXT = """PEP BRANDS\tPURCHASE ORDER
Procurement Department\tOriginal for Vendor
Purchase Order No.\tOrder Date\tCurrency
PO-2026-005\t22/11/2026\tINR (Rs.)
SUPPLIER\tDELIVER TO
Green Leaf Naturals\tPEP Brands - Bhiwandi Warehouse
Sr.\tItem Code\tItem Description\tQty\tRate (Rs.)\tAmount (Rs.)
1\tHY-305\tNiacinamide Face Toner 150ml\t600\t88.00\t52,800.00
2\tHY-311\tCeramide Moisturiser 50g\t450\t132.00\t59,400.00
MC-042\tCoffee Lip Balm 4.5g\t1,200\t28.50\t34,200.00
4\tHY-320\tHyaluronic Sheet Mask 25ml\t1,000\t45.00\t45,000.00
Amount in words: Rupees One Lakh Ninety-One Thousand Four Hundred Only\tGrand Total\tRs. 1,91,400.00
"""


def test_ocr_extracts_sample_4_and_passes_validation(monkeypatch):
    if not (REF_DIR / "sample_4_garbled.pdf").exists():
        return

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "IsErroredOnProcessing": False,
                "ParsedResults": [{"ParsedText": SAMPLE_4_OCR_TAB_TEXT}],
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            return FakeResp()

    monkeypatch.setattr(httpx, "Client", FakeClient)

    pdf_bytes = (REF_DIR / "sample_4_garbled.pdf").read_bytes()
    res = parse_po_pdf(pdf_bytes, allow_ocr=True, ocr_api_key="test-key")
    assert res.is_readable is True
    assert res.extraction_method == "ocr"
    assert res.po_number == "PO-2026-005"
    assert res.po_date.isoformat() == "2026-11-22"
    assert res.vendor_name == "Green Leaf Naturals"
    assert res.document_total_paise == 19140000
    assert len(res.line_items) == 4

    rep = validate_purchase_order(
        po_number=res.po_number,
        po_date=res.po_date,
        vendor_name=res.vendor_name,
        document_total_paise=res.document_total_paise,
        line_items=[
            {
                "sku": it.sku,
                "description": it.description,
                "quantity": it.quantity,
                "unit_price_paise": it.unit_price_paise,
                "line_total_paise": it.line_total_paise,
            }
            for it in res.line_items
        ],
        check_duplicate_db=False,
    )
    assert rep.is_valid is True


def test_ocr_failure_falls_back_to_manual(monkeypatch):
    if not (REF_DIR / "sample_4_garbled.pdf").exists():
        return

    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            raise httpx.ConnectError("OCR unreachable")

    monkeypatch.setattr(httpx, "Client", FailingClient)

    pdf_bytes = (REF_DIR / "sample_4_garbled.pdf").read_bytes()
    res = parse_po_pdf(pdf_bytes, allow_ocr=True, ocr_api_key="test-key")
    assert res.is_readable is False
    assert res.extraction_method == "manual"
    assert res.po_number is None
    assert res.line_items == []


def test_ocr_digit_misread_caught_by_financial_validation(monkeypatch):
    if not (REF_DIR / "sample_4_garbled.pdf").exists():
        return

    corrupted_ocr = SAMPLE_4_OCR_TAB_TEXT.replace("Rs. 1,91,400.00", "Rs. 1,99,400.00")

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "IsErroredOnProcessing": False,
                "ParsedResults": [{"ParsedText": corrupted_ocr}],
            }

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            return FakeResp()

    monkeypatch.setattr(httpx, "Client", FakeClient)

    pdf_bytes = (REF_DIR / "sample_4_garbled.pdf").read_bytes()
    res = parse_po_pdf(pdf_bytes, allow_ocr=True, ocr_api_key="test-key")
    assert res.extraction_method == "ocr"
    rep = validate_purchase_order(
        po_number=res.po_number,
        po_date=res.po_date,
        vendor_name=res.vendor_name,
        document_total_paise=res.document_total_paise,
        line_items=[
            {
                "sku": it.sku,
                "description": it.description,
                "quantity": it.quantity,
                "unit_price_paise": it.unit_price_paise,
                "line_total_paise": it.line_total_paise,
            }
            for it in res.line_items
        ],
        check_duplicate_db=False,
    )
    assert rep.is_valid is False
    assert rep.discrepancy_paise == 800000
