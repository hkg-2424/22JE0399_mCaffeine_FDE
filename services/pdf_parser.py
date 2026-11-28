"""Coordinate-aware deterministic PDF validation and Purchase Order extraction."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

import pymupdf

from services.validation import (
    normalize_po_number,
    normalize_vendor_name,
    parse_date_to_iso,
    parse_money_to_paise,
    parse_quantity,
)

MAX_PDF_PAGES = 20

_PO_DOMAIN_KEYWORDS = {
    "purchase",
    "order",
    "po",
    "date",
    "vendor",
    "supplier",
    "total",
    "qty",
    "quantity",
    "sku",
    "description",
    "amount",
    "price",
    "rate",
    "delivery",
    "payment",
    "invoice",
}

_HARMLESS_NON_ASCII = set("₹–—‘’“”•·°")


class PDFUploadError(Exception):
    """Raised when an uploaded file is invalid, oversized, encrypted, or corrupt."""


@dataclass
class ParsedLineItem:
    sku: str | None
    description: str
    quantity: Decimal | None
    unit_price_paise: int | None
    line_total_paise: int | None


@dataclass
class PDFExtractionResult:
    is_readable: bool
    extraction_method: str  # 'text_layer', 'nvidia_ocr', 'nvidia_ocr_llm', or 'manual'
    notice: str | None = None
    po_number: str | None = None
    po_date: date | None = None
    vendor_name: str | None = None
    document_total_paise: int | None = None
    line_items: list[ParsedLineItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ocr_json: dict[str, Any] | None = None
    cached_ocr_text: str | None = None
    cached_ocr_words_json: str | None = None
    used_cached_ocr: bool = False
    llm_invoked: bool = False


def validate_and_open_pdf(pdf_bytes: bytes, max_bytes: int) -> pymupdf.Document:
    """Validate upload size, PDF header, encryption, page limit, and open safely."""
    if not pdf_bytes:
        raise PDFUploadError("Uploaded file is empty.")
    if len(pdf_bytes) > max_bytes:
        raise PDFUploadError(
            f"PDF exceeds the maximum allowed size of {max_bytes // (1024 * 1024)} MB."
        )
    if not pdf_bytes.lstrip()[:8].startswith(b"%PDF-"):
        raise PDFUploadError("Invalid file format: only genuine PDF documents are accepted.")

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise PDFUploadError("The uploaded PDF appears corrupted or unreadable.") from exc

    if doc.is_encrypted or doc.needs_pass:
        doc.close()
        raise PDFUploadError("Encrypted or password-protected PDFs are not supported.")
    if len(doc) == 0 or len(doc) > MAX_PDF_PAGES:
        page_count = len(doc)
        doc.close()
        raise PDFUploadError(
            f"PDF page count ({page_count}) must be between 1 and {MAX_PDF_PAGES}."
        )
    return doc


def assess_text_readability(text: str) -> tuple[bool, str | None]:
    """Distinguish usable digital text layers from scans or garbled character encodings."""
    compact = re.sub(r"\s+", "", text or "")
    if len(compact) < 25:
        return (
            False,
            "This PDF appears to be a scanned image or contains no readable text layer. "
            "Please enter the purchase order details manually.",
        )

    suspicious = sum(
        1
        for ch in compact
        if (ord(ch) > 127 and ch not in _HARMLESS_NON_ASCII) or ord(ch) < 32
    )
    suspicious_ratio = suspicious / len(compact)
    if suspicious_ratio > 0.05:
        return (
            False,
            "This PDF's text layer appears garbled or encoded with non-standard glyphs and "
            "cannot be read reliably. Please enter the purchase order details manually.",
        )

    alpha_words = re.findall(r"[A-Za-z]{2,}", text)
    lower_tokens = {w.lower() for w in alpha_words}
    domain_hits = len(lower_tokens & _PO_DOMAIN_KEYWORDS)
    alnum_ratio = sum(1 for ch in compact if ch.isalnum()) / len(compact)

    if len(alpha_words) < 5 or alnum_ratio < 0.45 or domain_hits < 2:
        return (
            False,
            "Could not detect recognizable purchase order text in this PDF. "
            "Please enter the purchase order details manually.",
        )

    return True, None


def _cluster_words_into_rows(
    words: list[tuple], y_tolerance: float = 4.5
) -> list[list[tuple]]:
    """Group PyMuPDF word tuples (x0, y0, x1, y1, text, blk, ln, wn) into visual rows."""
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: ((w[1] + w[3]) / 2.0, w[0]))
    rows: list[list[tuple]] = []
    current_row: list[tuple] = [sorted_words[0]]
    current_y = (sorted_words[0][1] + sorted_words[0][3]) / 2.0

    for w in sorted_words[1:]:
        wy = (w[1] + w[3]) / 2.0
        if abs(wy - current_y) <= y_tolerance:
            current_row.append(w)
            current_y = sum((item[1] + item[3]) / 2.0 for item in current_row) / len(current_row)
        else:
            rows.append(sorted(current_row, key=lambda item: item[0]))
            current_row = [w]
            current_y = wy
    if current_row:
        rows.append(sorted(current_row, key=lambda item: item[0]))
    return rows


def _row_text(row: list[tuple]) -> str:
    return " ".join(w[4] for w in row).strip()


def _split_row_segments(row: list[tuple], gap_threshold: float = 28.0) -> list[dict[str, Any]]:
    """Split a visual row into horizontal segments separated by large x-gaps."""
    if not row:
        return []
    segments: list[list[tuple]] = [[row[0]]]
    for w in row[1:]:
        prev = segments[-1][-1]
        if (w[0] - prev[2]) > gap_threshold:
            segments.append([w])
        else:
            segments[-1].append(w)

    result = []
    for seg in segments:
        result.append(
            {
                "x0": min(w[0] for w in seg),
                "y0": min(w[1] for w in seg),
                "x1": max(w[2] for w in seg),
                "y1": max(w[3] for w in seg),
                "text": " ".join(w[4] for w in seg).strip(),
            }
        )
    return result


def _extract_header_fields(rows: list[list[tuple]]) -> dict[str, Any]:
    """Extract PO number, PO date, vendor name, and printed total from visual rows."""
    po_number: str | None = None
    po_date: date | None = None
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
        r"(?:PO\s+TOTAL|Grand\s+Total|Total\s+Amount|Net\s+Total|Order\s+Total)\s*[:\-]?\s*(.*)$",
        re.IGNORECASE,
    )

    row_segments = [_split_row_segments(r) for r in rows]

    def _find_below_value(row_idx: int, seg: dict[str, Any]) -> str | None:
        if row_idx + 1 >= len(row_segments):
            return None
        cx = (seg["x0"] + seg["x1"]) / 2.0
        for cand in row_segments[row_idx + 1]:
            if (cand["y0"] - seg["y1"]) > 28:
                continue
            overlap = min(seg["x1"], cand["x1"]) - max(seg["x0"], cand["x0"])
            if overlap > -10 or (cand["x0"] - 20 <= cx <= cand["x1"] + 60):
                return cand["text"]
        return None

    for idx, segs in enumerate(row_segments):
        for seg in segs:
            txt = seg["text"]

            if po_number is None:
                m = po_num_label_re.match(txt)
                if m:
                    val = m.group(1).strip()
                    if not val:
                        val = (_find_below_value(idx, seg) or "").strip()
                    if val:
                        po_number = normalize_po_number(val)

            if po_date is None:
                m = po_date_label_re.match(txt)
                if m:
                    val = m.group(1).strip()
                    if not val:
                        val = (_find_below_value(idx, seg) or "").strip()
                    parsed = parse_date_to_iso(val)
                    if parsed is not None:
                        po_date = parsed

            if vendor_name is None:
                m = vendor_label_re.match(txt)
                if m:
                    val = m.group(1).strip()
                    if not val:
                        val = (_find_below_value(idx, seg) or "").strip()
                    if val:
                        vendor_name = normalize_vendor_name(val)

            if document_total_paise is None:
                m = total_label_re.search(txt)
                if m:
                    val = m.group(1).strip()
                    if not val:
                        # Check remaining segments to the right on the same row
                        right_segs = [s for s in segs if s["x0"] > seg["x1"]]
                        if right_segs:
                            val = right_segs[0]["text"]
                    if val:
                        parsed_total = parse_money_to_paise(val)
                        if parsed_total is not None:
                            document_total_paise = parsed_total

    # Fallback full-text regex pass in case labels & values were merged/split unexpectedly
    full_text = "\n".join(_row_text(r) for r in rows)
    if po_number is None:
        m = re.search(
            r"(?:Purchase\s+Order\s+No\.?|P\.?\s*O\.?\s*(?:Number|No\.?|#)|Order\s+No\.?|PO\s+Number)\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-/]{2,30})",
            full_text,
            re.IGNORECASE,
        )
        if m:
            po_number = normalize_po_number(m.group(1))

    if po_date is None:
        m = re.search(
            r"(?:PO\s+Date|Order\s+Date)\s*[:\-]?\s*(\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
            full_text,
            re.IGNORECASE,
        )
        if m:
            po_date = parse_date_to_iso(m.group(1))

    return {
        "po_number": po_number,
        "po_date": po_date,
        "vendor_name": vendor_name,
        "document_total_paise": document_total_paise,
    }


def _detect_table_columns(row: list[tuple]) -> dict[str, tuple[float, float]] | None:
    """Detect whether a visual row is a PO line-item header and return column x-bounds."""
    segs = _split_row_segments(row, gap_threshold=14.0)
    col_map: dict[str, tuple[float, float]] = {}

    for seg in segs:
        label = seg["text"].strip().lower()
        bounds = (seg["x0"], seg["x1"])
        if re.fullmatch(r"sr\.?|s\.?\s*no\.?|#", label):
            col_map["sr"] = bounds
        elif label in {"sku", "item code", "code", "product code"}:
            col_map["sku"] = bounds
        elif label in {"description", "item description", "particulars", "item", "product"}:
            col_map["description"] = bounds
        elif label in {"qty", "quantity", "qty."}:
            col_map["qty"] = bounds
        elif re.search(r"unit\s*price|rate|price", label):
            col_map["unit_price"] = bounds
        elif re.search(r"amount|line\s*total|total", label) and "unit" not in label:
            col_map["amount"] = bounds

    required_signals = sum(
        1 for k in ("description", "qty", "unit_price", "amount") if k in col_map
    )
    if required_signals >= 3:
        return col_map
    return None


def _build_column_intervals(col_map: dict[str, tuple[float, float]]) -> list[tuple[str, float, float]]:
    """Convert header bounding boxes into non-overlapping [x_min, x_max) column intervals."""
    ordered = sorted(col_map.items(), key=lambda kv: (kv[1][0] + kv[1][1]) / 2.0)
    intervals: list[tuple[str, float, float]] = []

    for i, (name, (x0, x1)) in enumerate(ordered):
        left = 0.0 if i == 0 else intervals[-1][2]
        if i == len(ordered) - 1:
            right = 10000.0
        else:
            next_name, (nx0, nx1) = ordered[i + 1]
            if name == "description" and next_name in ("qty", "unit_price", "amount"):
                # Descriptions are left-aligned and can be wide; numbers are right-aligned near nx1.
                right = max(x1 + 15.0, nx0 - 28.0)
            else:
                right = (x1 + nx0) / 2.0
        intervals.append((name, left, right))
    return intervals


def _assign_word_to_column(
    word: tuple, intervals: list[tuple[str, float, float]]
) -> str:
    """Assign a word tuple to the column interval containing its horizontal center."""
    cx = (word[0] + word[2]) / 2.0
    for name, left, right in intervals:
        if left <= cx < right:
            return name
    # Fallback to nearest interval
    return min(intervals, key=lambda it: min(abs(cx - it[1]), abs(cx - it[2])))[0]


def _extract_line_items(rows: list[list[tuple]]) -> list[ParsedLineItem]:
    """Extract all line items (supporting wrapped descriptions) from table rows."""
    header_idx: int | None = None
    col_map: dict[str, tuple[float, float]] | None = None
    for idx, row in enumerate(rows):
        detected = _detect_table_columns(row)
        if detected is not None:
            header_idx = idx
            col_map = detected
            break

    if header_idx is None or col_map is None:
        return []

    intervals = _build_column_intervals(col_map)
    footer_stop_re = re.compile(
        r"^(?:PO\s+TOTAL|Grand\s+Total|Sub\s*Total|Total\s+Amount|Amount\s+in\s+words|"
        r"Terms\b|Notes\b|Authorised\s+Signatory|Authorized\s+Signatory)",
        re.IGNORECASE,
    )

    items: list[ParsedLineItem] = []
    last_row_y: float | None = None

    for row in rows[header_idx + 1 :]:
        full = _row_text(row)
        if not full:
            continue
        if footer_stop_re.search(full):
            break

        row_y = sum((w[1] + w[3]) / 2.0 for w in row) / len(row)
        buckets: dict[str, list[str]] = {name: [] for name, _, _ in intervals}
        for w in row:
            col = _assign_word_to_column(w, intervals)
            buckets[col].append(w[4])

        sku_txt = " ".join(buckets.get("sku", [])).strip() or None
        desc_txt = " ".join(buckets.get("description", [])).strip()
        qty_txt = " ".join(buckets.get("qty", [])).strip()
        unit_txt = " ".join(buckets.get("unit_price", [])).strip()
        amt_txt = " ".join(buckets.get("amount", [])).strip()
        sr_txt = " ".join(buckets.get("sr", [])).strip()

        qty_val = parse_quantity(qty_txt) if qty_txt else None
        unit_val = parse_money_to_paise(unit_txt) if unit_txt else None
        amt_val = parse_money_to_paise(amt_txt) if amt_txt else None

        has_numeric = any(v is not None for v in (qty_val, unit_val, amt_val))
        is_wrapped_desc = (
            bool(desc_txt)
            and not sku_txt
            and not sr_txt
            and not has_numeric
            and len(items) > 0
            and last_row_y is not None
            and (row_y - last_row_y) <= 24.0
        )

        if is_wrapped_desc:
            prev = items[-1]
            prev.description = f"{prev.description} {desc_txt}".strip()
            last_row_y = row_y
            continue

        if has_numeric or (sku_txt and desc_txt):
            items.append(
                ParsedLineItem(
                    sku=sku_txt,
                    description=desc_txt,
                    quantity=qty_val,
                    unit_price_paise=unit_val,
                    line_total_paise=amt_val,
                )
            )
            last_row_y = row_y

    return items


def _extract_structured_po_from_page_words(
    page_words: list[list[tuple]],
) -> tuple[dict[str, Any], list[ParsedLineItem], list[str]]:
    """Run coordinate-aware header and line-item extraction on per-page word tuples."""
    if not page_words:
        return (
            {
                "po_number": None,
                "po_date": None,
                "vendor_name": None,
                "document_total_paise": None,
            },
            [],
            [],
        )

    rows_page0 = _cluster_words_into_rows(page_words[0])
    header = _extract_header_fields(rows_page0)

    all_items: list[ParsedLineItem] = []
    for words in page_words:
        page_rows = _cluster_words_into_rows(words)
        all_items.extend(_extract_line_items(page_rows))
        if any(
            header[k] is None
            for k in ("po_number", "po_date", "vendor_name", "document_total_paise")
        ):
            extra_header = _extract_header_fields(page_rows)
            for key in ("po_number", "po_date", "vendor_name", "document_total_paise"):
                if header[key] is None and extra_header[key] is not None:
                    header[key] = extra_header[key]

    warnings: list[str] = []
    if not header["po_number"]:
        warnings.append("PO number could not be extracted; please verify manually.")
    if not header["po_date"]:
        warnings.append("PO date could not be extracted; please verify manually.")
    if not header["vendor_name"]:
        warnings.append("Vendor name could not be extracted; please verify manually.")
    if header["document_total_paise"] is None:
        warnings.append("Printed PO total could not be extracted; please verify manually.")

    return header, all_items, warnings


def parse_po_pdf(
    pdf_bytes: bytes,
    max_bytes: int = 5 * 1024 * 1024,
) -> PDFExtractionResult:
    """Stage 1: Validate PDF and run primary PyMuPDF text-layer extraction."""
    doc = validate_and_open_pdf(pdf_bytes, max_bytes=max_bytes)
    try:
        full_text_parts = [page.get_text("text") or "" for page in doc]
        full_text = "\n".join(full_text_parts)
        is_readable, notice = assess_text_readability(full_text)

        if not is_readable:
            return PDFExtractionResult(
                is_readable=False,
                extraction_method="manual",
                notice=notice,
            )

        page_words = [page.get_text("words") for page in doc]
        header, all_items, warnings = _extract_structured_po_from_page_words(page_words)

        return PDFExtractionResult(
            is_readable=True,
            extraction_method="text_layer",
            notice=None,
            po_number=header["po_number"],
            po_date=header["po_date"],
            vendor_name=header["vendor_name"],
            document_total_paise=header["document_total_paise"],
            line_items=all_items,
            warnings=warnings,
        )
    finally:
        doc.close()


def _build_canonical_ocr_json(
    *,
    po_number: str | None,
    po_date: date | None,
    vendor_name: str | None,
    document_total_paise: int | None,
    line_items: list[ParsedLineItem],
) -> dict[str, Any]:
    return {
        "po_number": po_number,
        "po_date": po_date.strftime("%d-%m-%Y") if po_date else None,
        "vendor_name": vendor_name,
        "line_items": [
            {
                "sku": it.sku,
                "description": it.description,
                "item_name": it.description,
                "quantity": float(it.quantity) if it.quantity is not None else None,
                "count": float(it.quantity) if it.quantity is not None else None,
                "unit_price": (
                    round(it.unit_price_paise / 100.0, 2)
                    if it.unit_price_paise is not None
                    else None
                ),
                "line_total": (
                    round(it.line_total_paise / 100.0, 2)
                    if it.line_total_paise is not None
                    else None
                ),
            }
            for it in line_items
        ],
        "document_total": (
            round(document_total_paise / 100.0, 2)
            if document_total_paise is not None
            else None
        ),
    }


def render_page_words_as_layout_text(page_words: list[list[tuple]]) -> str:
    """Reconstruct column-aligned reading-order text from word tuples for deterministic/LLM parsing."""
    lines: list[str] = []
    for words in page_words:
        for row in _cluster_words_into_rows(words):
            segs = _split_row_segments(row, gap_threshold=18.0)
            row_line = "  |  ".join(s["text"] for s in segs if s["text"]).strip()
            if row_line:
                lines.append(row_line)
    return "\n".join(lines).strip()


def _is_complete_po_extraction(
    header: dict[str, Any], items: list[ParsedLineItem]
) -> bool:
    """Return True when deterministic parsing found header, total, AND valid line items."""
    if not (
        header.get("po_number")
        and header.get("po_date")
        and header.get("vendor_name")
        and header.get("document_total_paise") is not None
        and items
    ):
        return False
    return any(
        bool(it.description)
        and it.quantity is not None
        and it.unit_price_paise is not None
        and it.line_total_paise is not None
        for it in items
    )


def _deserialize_cached_page_words(words_json: str | None) -> list[list[tuple]] | None:
    if not words_json:
        return None
    try:
        raw = json.loads(words_json)
    except ValueError:
        return None
    if not isinstance(raw, list):
        return None
    pages: list[list[tuple]] = []
    for page in raw:
        if not isinstance(page, list):
            return None
        tuples: list[tuple] = []
        for w in page:
            if isinstance(w, (list, tuple)) and len(w) >= 5:
                tuples.append(tuple(w))
        pages.append(tuples)
    return pages


def extract_po_with_nvidia_ocr(
    pdf_bytes: bytes,
    *,
    max_bytes: int = 5 * 1024 * 1024,
    api_key: str,
    enabled: bool,
    timeout_seconds: float = 22.0,
    llm_enabled: bool = True,
    llm_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b",
    cached_ocr_text: str | None = None,
    cached_ocr_words_json: str | None = None,
    force_rescan: bool = False,
) -> PDFExtractionResult:
    """Stages 2 -> 3 -> 4: NVIDIA OCR -> deterministic parser -> secondary text LLM fallback."""
    from services.llm_extractor import structure_ocr_text_with_llm
    from services.ocr_service import (
        MAX_WALL_CLOCK_OCR_SECONDS,
        run_nvidia_ocr_on_document,
    )

    doc = validate_and_open_pdf(pdf_bytes, max_bytes=max_bytes)
    try:
        # Stage 1 guard: never invoke external models if PyMuPDF already extracted complete PO data
        full_text_parts = [page.get_text("text") or "" for page in doc]
        full_text = "\n".join(full_text_parts)
        is_readable, _ = assess_text_readability(full_text)
        if is_readable:
            page_words = [page.get_text("words") for page in doc]
            header, all_items, warnings = _extract_structured_po_from_page_words(page_words)
            if bool(
                header["po_number"]
                and header["document_total_paise"] is not None
                and len(all_items) > 0
            ):
                return PDFExtractionResult(
                    is_readable=True,
                    extraction_method="text_layer",
                    notice=None,
                    po_number=header["po_number"],
                    po_date=header["po_date"],
                    vendor_name=header["vendor_name"],
                    document_total_paise=header["document_total_paise"],
                    line_items=all_items,
                    warnings=warnings,
                )

        wall_budget = min(max(float(timeout_seconds), 4.0), MAX_WALL_CLOCK_OCR_SECONDS)
        deadline = time.monotonic() + wall_budget

        # Stage 2: Reuse cached OCR if present unless force_rescan=True; otherwise call NVIDIA OCR
        ocr_page_words = (
            _deserialize_cached_page_words(cached_ocr_words_json)
            if (cached_ocr_text and not force_rescan)
            else None
        )
        if cached_ocr_text and not force_rescan and ocr_page_words is not None:
            layout_text = cached_ocr_text
            words_json_str = cached_ocr_words_json
            used_cache = True
        else:
            ocr_outcome = run_nvidia_ocr_on_document(
                doc,
                api_key=api_key,
                enabled=enabled,
                timeout_seconds=timeout_seconds,
                deadline=deadline,
            )
            if not ocr_outcome.succeeded:
                return PDFExtractionResult(
                    is_readable=False,
                    extraction_method="manual",
                    notice=ocr_outcome.user_message,
                )
            ocr_page_words = ocr_outcome.page_words
            layout_text = (
                render_page_words_as_layout_text(ocr_page_words)
                or ocr_outcome.full_text
            )
            words_json_str = json.dumps(ocr_page_words)
            used_cache = False

        # Stage 3: Deterministic parsing on NVIDIA OCR output
        det_readable, _det_notice = assess_text_readability(layout_text)
        det_header, det_items, det_warnings = _extract_structured_po_from_page_words(
            ocr_page_words or []
        )

        if det_readable and _is_complete_po_extraction(det_header, det_items):
            return PDFExtractionResult(
                is_readable=True,
                extraction_method="nvidia_ocr",
                notice=(
                    "Extracted via NVIDIA OCR + deterministic table parser. All fields and "
                    "item counts remain editable below — verify before submitting."
                ),
                po_number=det_header["po_number"],
                po_date=det_header["po_date"],
                vendor_name=det_header["vendor_name"],
                document_total_paise=det_header["document_total_paise"],
                line_items=det_items,
                warnings=det_warnings,
                ocr_json=_build_canonical_ocr_json(
                    po_number=det_header["po_number"],
                    po_date=det_header["po_date"],
                    vendor_name=det_header["vendor_name"],
                    document_total_paise=det_header["document_total_paise"],
                    line_items=det_items,
                ),
                cached_ocr_text=layout_text,
                cached_ocr_words_json=words_json_str,
                used_cached_ocr=used_cache,
                llm_invoked=False,
            )

        # Stage 4: Secondary text LLM structured extraction ONLY when deterministic OCR parsing was incomplete
        llm_outcome = structure_ocr_text_with_llm(
            layout_text,
            api_key=api_key,
            enabled=llm_enabled,
            model=llm_model,
            deadline=deadline,
        )
        if llm_outcome.succeeded and llm_outcome.structured_data is not None:
            sd = llm_outcome.structured_data
            llm_items = [
                ParsedLineItem(
                    sku=it["sku"],
                    description=it["description"],
                    quantity=it["quantity"],
                    unit_price_paise=it["unit_price_paise"],
                    line_total_paise=it["line_total_paise"],
                )
                for it in sd["line_items"]
            ]
            warnings = []
            if not sd["po_number"]:
                warnings.append("PO number could not be extracted; please verify manually.")
            if not sd["po_date"]:
                warnings.append("PO date could not be extracted; please verify manually.")
            if not sd["vendor_name"]:
                warnings.append("Vendor name could not be extracted; please verify manually.")
            if sd["document_total_paise"] is None:
                warnings.append("Printed PO total could not be extracted; please verify manually.")

            return PDFExtractionResult(
                is_readable=True,
                extraction_method="nvidia_ocr_llm",
                notice=(
                    "Extracted via NVIDIA OCR + secondary AI JSON structuring. Verify all "
                    "fields and line items carefully before saving or submitting."
                ),
                po_number=sd["po_number"],
                po_date=sd["po_date"],
                vendor_name=sd["vendor_name"],
                document_total_paise=sd["document_total_paise"],
                line_items=llm_items,
                warnings=warnings,
                ocr_json=llm_outcome.po_json,
                cached_ocr_text=layout_text,
                cached_ocr_words_json=words_json_str,
                used_cached_ocr=used_cache,
                llm_invoked=True,
            )

        # If Stage 4 LLM failed/disabled/malformed, keep partial Stage 3 deterministic fields if usable
        has_partial_det = bool(
            det_readable
            and (det_header["po_number"] or det_header["vendor_name"] or len(det_items) > 0)
        )
        if has_partial_det:
            return PDFExtractionResult(
                is_readable=True,
                extraction_method="nvidia_ocr",
                notice=(
                    "Extracted partial fields via NVIDIA OCR ("
                    + (llm_outcome.user_message or "secondary LLM unavailable")
                    + "). Review and complete missing fields manually below."
                ),
                po_number=det_header["po_number"],
                po_date=det_header["po_date"],
                vendor_name=det_header["vendor_name"],
                document_total_paise=det_header["document_total_paise"],
                line_items=det_items,
                warnings=det_warnings,
                ocr_json=_build_canonical_ocr_json(
                    po_number=det_header["po_number"],
                    po_date=det_header["po_date"],
                    vendor_name=det_header["vendor_name"],
                    document_total_paise=det_header["document_total_paise"],
                    line_items=det_items,
                ),
                cached_ocr_text=layout_text,
                cached_ocr_words_json=words_json_str,
                used_cached_ocr=used_cache,
                llm_invoked=True,
            )

        return PDFExtractionResult(
            is_readable=False,
            extraction_method="manual",
            notice=(
                llm_outcome.user_message
                or "NVIDIA OCR could not structure recognizable purchase order fields from this document. "
                "The original PDF and OCR text are preserved — please enter details manually."
            ),
            cached_ocr_text=layout_text,
            cached_ocr_words_json=words_json_str,
            used_cached_ocr=used_cache,
            llm_invoked=True,
        )
    finally:
        doc.close()
