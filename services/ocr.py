"""Lightweight optional OCR fallback for scanned or garbled-text-layer PDFs.

Uses OCR.space's free HTTPS REST API (Engine 2 table mode) so Render's 512 MB RAM
Python container needs zero heavy local ML/OCR binaries. Any network failure,
rate limit, or unreadable response safely falls back to manual entry.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
import pymupdf

from services.validation import (
    normalize_po_number,
    normalize_vendor_name,
    parse_date_to_iso,
    parse_money_to_paise,
    parse_quantity,
)

MAX_OCR_PAGES = 2
OCR_TIMEOUT_SECONDS = 18.0


def ocr_pdf_pages_to_text(
    doc: pymupdf.Document,
    *,
    api_key: str = "helloworld",
    endpoint: str = "https://api.ocr.space/parse/image",
) -> str | None:
    """Render up to MAX_OCR_PAGES PDF pages to PNG and extract tab-delimited text via OCR."""
    if not api_key:
        return None

    text_chunks: list[str] = []
    page_limit = min(len(doc), MAX_OCR_PAGES)
    for idx in range(page_limit):
        pix = doc[idx].get_pixmap(dpi=200)
        png_bytes = pix.tobytes("png")
        try:
            with httpx.Client(timeout=OCR_TIMEOUT_SECONDS) as client:
                resp = client.post(
                    endpoint,
                    data={
                        "apikey": api_key,
                        "language": "eng",
                        "OCREngine": "2",
                        "isTable": "true",
                        "scale": "true",
                    },
                    files={"file": (f"page_{idx + 1}.png", png_bytes, "image/png")},
                )
            if resp.status_code != 200:
                return None
            payload = resp.json()
            if payload.get("IsErroredOnProcessing"):
                return None
            parsed_results = payload.get("ParsedResults") or []
            page_text = "\n".join(
                (item.get("ParsedText") or "").strip() for item in parsed_results
            ).strip()
            if page_text:
                text_chunks.append(page_text)
        except Exception:
            return None

    combined = "\n".join(text_chunks).strip()
    return combined or None


def parse_ocr_tab_text(text: str) -> dict[str, Any]:
    """Parse tab-delimited OCR output (including boxed-grid headers and Sr. tables)."""
    lines = [
        [cell.strip() for cell in raw_line.split("\t") if cell.strip()]
        for raw_line in text.splitlines()
        if raw_line.strip()
    ]

    po_number: str | None = None
    po_date = None
    vendor_name: str | None = None
    document_total_paise: int | None = None

    po_num_label_re = re.compile(
        r"^(?:Purchase\s+Order\s+No\.?|Purchase\s+Order\s+Number|P\.?\s*O\.?\s*(?:Number|No\.?|#)|"
        r"Order\s+No\.?|Order\s+Number|PO\s+Number|PO\s+No\.?)\s*[:#-]?\s*(.*)$",
        re.IGNORECASE,
    )
    po_date_label_re = re.compile(
        r"^(?:PO\s+Date|P\.?\s*O\.?\s*Date|Order\s+Date)\s*[:\-]?\s*(.*)$",
        re.IGNORECASE,
    )
    vendor_label_re = re.compile(
        r"^(?:Vendor(?:\s+Name)?|Supplier(?:\s+Name)?)\s*[:\-]?\s*(.*)$",
        re.IGNORECASE,
    )
    total_label_re = re.compile(
        r"^(?:PO\s+TOTAL|Grand\s+Total|Total\s+Amount|Net\s+Total|Order\s+Total)\s*[:\-]?\s*(.*)$",
        re.IGNORECASE,
    )

    for idx, cells in enumerate(lines):
        next_cells = lines[idx + 1] if idx + 1 < len(lines) else []
        for col_idx, cell in enumerate(cells):
            if po_number is None:
                m = po_num_label_re.match(cell)
                if m:
                    val = m.group(1).strip() or (
                        next_cells[col_idx] if col_idx < len(next_cells) else ""
                    )
                    if val:
                        po_number = normalize_po_number(val)

            if po_date is None:
                m = po_date_label_re.match(cell)
                if m:
                    val = m.group(1).strip() or (
                        next_cells[col_idx] if col_idx < len(next_cells) else ""
                    )
                    parsed = parse_date_to_iso(val)
                    if parsed is not None:
                        po_date = parsed

            if vendor_name is None:
                m = vendor_label_re.match(cell)
                if m:
                    val = m.group(1).strip() or (
                        next_cells[col_idx] if col_idx < len(next_cells) else ""
                    )
                    if val:
                        vendor_name = normalize_vendor_name(val)

            if document_total_paise is None:
                m = total_label_re.match(cell)
                if m:
                    val = m.group(1).strip() or (
                        cells[col_idx + 1] if col_idx + 1 < len(cells) else ""
                    )
                    parsed_tot = parse_money_to_paise(val)
                    if parsed_tot is not None:
                        document_total_paise = parsed_tot

    # Locate table header row
    header_idx: int | None = None
    col_names: list[str] = []
    for idx, cells in enumerate(lines):
        joined = " ".join(cells).lower()
        has_qty = any(re.fullmatch(r"qty\.?|quantity", c.lower()) for c in cells)
        has_amt = any(re.search(r"amount|line\s*total|total", c.lower()) for c in cells)
        has_desc = "description" in joined or "particulars" in joined
        if has_qty and has_amt and has_desc:
            header_idx = idx
            for c in cells:
                cl = c.lower()
                if re.fullmatch(r"sr\.?|s\.?\s*no\.?|#", cl):
                    col_names.append("sr")
                elif cl in {"sku", "item code", "code", "product code"}:
                    col_names.append("sku")
                elif "description" in cl or "particulars" in cl:
                    col_names.append("description")
                elif re.fullmatch(r"qty\.?|quantity", cl):
                    col_names.append("qty")
                elif re.search(r"unit\s*price|rate|price", cl):
                    col_names.append("unit_price")
                elif re.search(r"amount|line\s*total|total", cl):
                    col_names.append("amount")
                else:
                    col_names.append("other")
            break

    line_items: list[dict[str, Any]] = []
    stop_re = re.compile(
        r"^(?:PO\s+TOTAL|Grand\s+Total|Amount\s+in\s+words|Terms\b|Notes\b|For\b)",
        re.IGNORECASE,
    )

    if header_idx is not None:
        has_sr = "sr" in col_names
        no_sr_cols = [c for c in col_names if c != "sr"]
        for cells in lines[header_idx + 1 :]:
            if any(stop_re.match(c) for c in cells):
                break
            # OCR occasionally omits the Sr. cell on a row; align cleanly
            if len(cells) == len(col_names):
                active_cols = col_names
            elif has_sr and len(cells) == len(no_sr_cols):
                active_cols = no_sr_cols
            else:
                continue

            row_map = dict(zip(active_cols, cells))
            qty = parse_quantity(row_map.get("qty"))
            unit_p = parse_money_to_paise(row_map.get("unit_price"))
            amt_p = parse_money_to_paise(row_map.get("amount"))
            desc = (row_map.get("description") or "").strip()
            sku = (row_map.get("sku") or "").strip() or None
            if qty is not None or unit_p is not None or amt_p is not None:
                line_items.append(
                    {
                        "sku": sku,
                        "description": desc,
                        "quantity": qty,
                        "unit_price_paise": unit_p,
                        "line_total_paise": amt_p,
                    }
                )

    return {
        "po_number": po_number,
        "po_date": po_date,
        "vendor_name": vendor_name,
        "document_total_paise": document_total_paise,
        "line_items": line_items,
    }
