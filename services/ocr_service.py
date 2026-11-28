"""NVIDIA OCR & Multimodal JSON extraction service for scanned, garbled, or hard-layout PDFs.

Invoked strictly as Stage 2 fallback after PyMuPDF Stage 1 detects an unreadable
text layer OR incomplete structured PO extraction, AND the user grants explicit
consent to transmit rendered page images to NVIDIA's hosted API:
  - Stage 2A (Primary): NVIDIA NIM Vision-Language endpoint (integrate.api.nvidia.com)
    using `nvidia/nemotron-3.5-super-vl-120b-a12b` (with fallback to
    `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`), prompted via
    MASTER_PO_OCR_PROMPT to return direct compatible JSON containing header fields
    and line_items with `item_name` and `count`.
  - Stage 2B (Fallback): NVIDIA Nemotron OCR v2 CV endpoint (ai.api.nvidia.com)
    converting normalized bounding-box detections into layout word coordinates.

Images are adaptively rendered to compressed JPEG (< 170 KB base64 per page) to
respect NVIDIA NVCF/NIM inline payload limits cleanly without 413/400 errors.
Never exposes API keys or supplier document payloads in logs, client bundles, or errors.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

import httpx
import pymupdf

from services.validation import (
    normalize_po_number,
    normalize_vendor_name,
    parse_date_to_iso,
    parse_money_to_paise,
    parse_quantity,
)

logger = logging.getLogger(__name__)

NVIDIA_VLM_ENDPOINT = "https://integrate.api.nvidia.com/v1/chat/completions"
DEFAULT_NVIDIA_VLM_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
NVIDIA_OCR_ENDPOINT = "https://ai.api.nvidia.com/v1/cv/nvidia/nemotron-ocr-v2"
NVIDIA_OCR_FALLBACK_ENDPOINT = "https://ai.api.nvidia.com/v1/cv/nvidia/nemotron-ocr-v1"
NVIDIA_OCR_MODEL = "nvidia/nemotron-ocr-v2"
MAX_OCR_PAGES = 2
MAX_BASE64_BYTES_PER_PAGE = 170_000
MAX_WALL_CLOCK_OCR_SECONDS = 22.0
DEFAULT_OCR_TIMEOUT_SECONDS = 22.0

MASTER_PO_OCR_PROMPT = """You are a deterministic Purchase Order OCR-to-JSON extraction engine for PEP Brands.
Carefully inspect all provided purchase order page image(s) and extract every visible field into ONE strict valid JSON object.

OUTPUT FORMAT (return ONLY raw JSON matching this exact schema — no markdown fences, no commentary):
{
  "po_number": "string or null (e.g. PO-2026-005)",
  "po_date": "string in DD-MM-YYYY format or null",
  "vendor_name": "string supplier/vendor legal name or null",
  "document_total": "number or null (printed Grand Total / PO Total in INR, plain decimal e.g. 191400.00)",
  "line_items": [
    {
      "sku": "string item code/SKU or null",
      "item_name": "string full product/item name and description (merge wrapped lines with single spaces)",
      "count": "number item quantity/count strictly from Qty column (e.g. 600)",
      "unit_price": "number rate per unit in INR (e.g. 88.00)",
      "line_total": "number line amount in INR (e.g. 52800.00)"
    }
  ]
}

STRICT EXTRACTION RULES:
1. Output schema compatibility: Every line item MUST include "item_name" (exact product name/description) and "count" (exact numeric item quantity), along with "sku", "unit_price", and "line_total".
2. Wrapped rows: If a product description wraps onto a continuation line with no new Qty/Rate/Amount, merge it cleanly into the preceding item's "item_name".
3. Currency & commas: Convert Indian or Western formatted numbers (e.g. "Rs. 1,91,400.00", "₹52,800.00") to plain JSON numbers (191400.00, 52800.00).
4. Zero fabrication & zero silent correction: Never guess missing fields (use null) and NEVER alter printed totals or line totals to make math reconcile; preserve printed numbers verbatim so server-side reconciliation can audit discrepancies.
5. Return raw JSON only."""


@dataclass
class OCRExtractionOutcome:
    """Outcome of invoking NVIDIA multimodal JSON OCR / CV OCR on a PDF document."""

    succeeded: bool
    full_text: str = ""
    page_words: list[list[tuple]] = field(default_factory=list)
    structured_data: dict[str, Any] | None = None
    ocr_json: dict[str, Any] | None = None
    engine_used: str | None = None
    error_code: str | None = None
    user_message: str | None = None


def is_nvidia_ocr_configured(config: Mapping[str, Any]) -> bool:
    """Return True only when NVIDIA OCR is explicitly enabled and an API key is present."""
    enabled = bool(config.get("NVIDIA_OCR_ENABLED", False))
    api_key = str(config.get("NVIDIA_API_KEY") or "").strip()
    return enabled and bool(api_key)


def _strip_json_fences(raw_text: str) -> str:
    """Remove optional ```json ... ``` markdown wrappers if returned by a VLM."""
    cleaned = (raw_text or "").strip()
    fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return cleaned[first_brace : last_brace + 1]
    return cleaned


def _parse_prompted_ocr_json(raw_content: str) -> dict[str, Any] | None:
    """Parse and validate prompted NVIDIA JSON into normalized PO fields + compatible JSON."""
    if not raw_content or not raw_content.strip():
        return None
    try:
        parsed = json.loads(_strip_json_fences(raw_content))
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None

    po_number = normalize_po_number(parsed.get("po_number"))
    po_date = parse_date_to_iso(parsed.get("po_date"))
    vendor_name = normalize_vendor_name(parsed.get("vendor_name"))
    raw_doc_total = parsed.get("document_total")
    document_total_paise = (
        parse_money_to_paise(f"{raw_doc_total}")
        if raw_doc_total is not None
        else None
    )

    raw_items = parsed.get("line_items")
    if raw_items is None and isinstance(parsed.get("items"), list):
        raw_items = parsed.get("items")
    if not isinstance(raw_items, list):
        raw_items = []

    normalized_items: list[dict[str, Any]] = []
    json_items: list[dict[str, Any]] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        item_name = str(
            entry.get("item_name")
            or entry.get("description")
            or entry.get("name")
            or ""
        ).strip()
        sku = str(entry.get("sku") or entry.get("item_code") or "").strip() or None
        raw_count = (
            entry.get("count")
            if entry.get("count") is not None
            else (entry.get("quantity") if entry.get("quantity") is not None else entry.get("qty"))
        )
        qty_val = parse_quantity(f"{raw_count}" if raw_count is not None else None)
        raw_unit = entry.get("unit_price") if entry.get("unit_price") is not None else entry.get("rate")
        unit_paise = parse_money_to_paise(f"{raw_unit}" if raw_unit is not None else None)
        raw_total = entry.get("line_total") if entry.get("line_total") is not None else entry.get("amount")
        line_paise = parse_money_to_paise(f"{raw_total}" if raw_total is not None else None)

        if not item_name and not sku and qty_val is None and unit_paise is None and line_paise is None:
            continue

        normalized_items.append(
            {
                "sku": sku,
                "description": item_name,
                "quantity": qty_val,
                "unit_price_paise": unit_paise,
                "line_total_paise": line_paise,
            }
        )
        json_items.append(
            {
                "sku": sku,
                "item_name": item_name,
                "count": float(qty_val) if qty_val is not None else None,
                "unit_price": round(unit_paise / 100.0, 2) if unit_paise is not None else None,
                "line_total": round(line_paise / 100.0, 2) if line_paise is not None else None,
            }
        )

    if not any((po_number, po_date, vendor_name, document_total_paise is not None, normalized_items)):
        return None

    canonical_json = {
        "po_number": po_number,
        "po_date": po_date.strftime("%d-%m-%Y") if po_date else None,
        "vendor_name": vendor_name,
        "document_total": (
            round(document_total_paise / 100.0, 2)
            if document_total_paise is not None
            else None
        ),
        "line_items": json_items,
    }
    return {
        "po_number": po_number,
        "po_date": po_date,
        "vendor_name": vendor_name,
        "document_total_paise": document_total_paise,
        "line_items": normalized_items,
        "ocr_json": canonical_json,
    }


def _extract_bbox_coords(
    detection: dict[str, Any],
    page_width: float,
    page_height: float,
    img_width: float,
    img_height: float,
    fallback_idx: int,
) -> tuple[float, float, float, float]:
    """Normalize NVIDIA text detection bounding boxes into PDF point coordinates."""
    bbox = detection.get("bounding_box")
    x0 = y0 = x1 = y1 = None

    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        try:
            x0, y0, x1, y1 = (float(v) for v in bbox)
        except (TypeError, ValueError):
            x0 = y0 = x1 = y1 = None
    elif isinstance(bbox, dict) and isinstance(bbox.get("points"), list) and bbox["points"]:
        xs: list[float] = []
        ys: list[float] = []
        for pt in bbox["points"]:
            if isinstance(pt, dict) and "x" in pt and "y" in pt:
                try:
                    xs.append(float(pt["x"]))
                    ys.append(float(pt["y"]))
                except (TypeError, ValueError):
                    continue
        if xs and ys:
            x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    elif all(k in detection for k in ("left", "upper", "right", "lower")):
        try:
            x0 = float(detection["left"])
            y0 = float(detection["upper"])
            x1 = float(detection["right"])
            y1 = float(detection["lower"])
        except (TypeError, ValueError):
            x0 = y0 = x1 = y1 = None

    if x0 is None or y0 is None or x1 is None or y1 is None:
        base_y = 40.0 + fallback_idx * 16.0
        return (40.0, base_y, 240.0, base_y + 12.0)

    if max(abs(x0), abs(y0), abs(x1), abs(y1)) <= 1.5:
        sx0, sx1 = x0 * page_width, x1 * page_width
        sy0, sy1 = y0 * page_height, y1 * page_height
    else:
        scale_x = page_width / max(img_width, 1.0)
        scale_y = page_height / max(img_height, 1.0)
        sx0, sx1 = x0 * scale_x, x1 * scale_x
        sy0, sy1 = y0 * scale_y, y1 * scale_y

    return (min(sx0, sx1), min(sy0, sy1), max(sx0, sx1), max(sy0, sy1))


def _detections_to_word_tuples(
    detections: list[dict[str, Any]],
    *,
    page_width: float,
    page_height: float,
    img_width: float,
    img_height: float,
) -> tuple[list[tuple], list[str]]:
    """Convert NVIDIA text detections into PyMuPDF-compatible word tuples and raw tokens."""
    word_tuples: list[tuple] = []
    text_tokens: list[str] = []

    for idx, det in enumerate(detections):
        if not isinstance(det, dict):
            continue
        raw_text = str(det.get("text") or "").strip()
        if not raw_text:
            continue
        text_tokens.append(raw_text)

        x0, y0, x1, y1 = _extract_bbox_coords(
            det, page_width, page_height, img_width, img_height, idx
        )
        tokens = raw_text.split()
        if len(tokens) == 1:
            word_tuples.append((x0, y0, x1, y1, tokens[0], 0, idx, 0))
            continue

        total_chars = max(sum(len(t) for t in tokens), 1)
        box_w = max(x1 - x0, float(len(raw_text)) * 4.0)
        cursor_x = x0
        for w_idx, tok in enumerate(tokens):
            share = (len(tok) / total_chars) * box_w
            wx1 = min(x1, cursor_x + max(share, 2.0)) if w_idx < len(tokens) - 1 else x1
            word_tuples.append((cursor_x, y0, max(wx1, cursor_x + 1.0), y1, tok, 0, idx, w_idx))
            cursor_x = wx1 + 3.0

    return word_tuples, text_tokens


def _extract_detections_from_response(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract text_detections list safely from NVIDIA Nemotron OCR CV JSON payload."""
    data = payload.get("data")
    if isinstance(data, list) and data:
        detections: list[dict[str, Any]] = []
        for entry in data:
            if isinstance(entry, dict) and isinstance(entry.get("text_detections"), list):
                detections.extend(entry["text_detections"])
            elif isinstance(entry, dict) and "text" in entry:
                detections.append(entry)
        return detections
    if isinstance(payload.get("text_detections"), list):
        return payload["text_detections"]
    return []


def _render_page_jpeg_under_limit(page: pymupdf.Page) -> tuple[str, int, int]:
    """Render a PDF page to compressed JPEG staying under NVIDIA NVCF inline size & 512MB RAM limits."""
    max_dim = max(float(page.rect.width or 595.0), float(page.rect.height or 842.0))
    # Cap starting DPI for huge vector/scan canvases so pixmaps stay small in Render 512MB RAM
    base_dpi = 144 if max_dim <= 900 else max(int(144 * 900.0 / max_dim), 60)
    profiles = (
        (base_dpi, 82),
        (min(base_dpi, 120), 74),
        (min(base_dpi, 96), 68),
        (72, 60),
    )
    last_b64 = ""
    last_w = 1
    last_h = 1
    for dpi, quality in profiles:
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        jpeg_bytes = pix.tobytes("jpeg", jpg_quality=quality)
        w, h = int(pix.width or 1), int(pix.height or 1)
        del pix
        b64 = base64.b64encode(jpeg_bytes).decode("ascii")
        last_b64, last_w, last_h = b64, w, h
        if len(b64) <= MAX_BASE64_BYTES_PER_PAGE:
            break
    return last_b64, last_w, last_h


def _render_pdf_pages_jpeg(doc: pymupdf.Document) -> list[dict[str, Any]]:
    """Render up to MAX_OCR_PAGES PDF pages into compact Base64 JPEG data payloads."""
    rendered: list[dict[str, Any]] = []
    for idx in range(min(len(doc), MAX_OCR_PAGES)):
        page = doc[idx]
        b64, img_w, img_h = _render_page_jpeg_under_limit(page)
        rendered.append(
            {
                "index": idx,
                "b64": b64,
                "mime": "image/jpeg",
                "page_width": float(page.rect.width or 595.0),
                "page_height": float(page.rect.height or 842.0),
                "img_width": float(img_w),
                "img_height": float(img_h),
            }
        )
    return rendered


def _http_error_outcome(status_code: int, *, stage: str = "nvidia") -> OCRExtractionOutcome:
    logger.warning("NVIDIA OCR upstream HTTP failure stage=%s status=%s", stage, status_code)
    if status_code in (401, 403):
        return OCRExtractionOutcome(
            succeeded=False,
            error_code="auth_error",
            user_message=(
                "NVIDIA OCR authentication failed or access was denied. "
                "The original PDF is preserved — please enter details manually."
            ),
        )
    if status_code in (402, 429):
        return OCRExtractionOutcome(
            succeeded=False,
            error_code="quota_exceeded",
            user_message=(
                "NVIDIA OCR free-tier quota or rate limit was reached. "
                "The original PDF is preserved — please enter details manually."
            ),
        )
    return OCRExtractionOutcome(
        succeeded=False,
        error_code=f"http_{status_code}",
        user_message=(
            f"NVIDIA OCR service returned an error (HTTP {status_code}) while reading this "
            "PDF. The original PDF is preserved — please enter details manually."
        ),
    )


def _run_cv_ocr(
    client: httpx.Client,
    rendered_pages: list[dict[str, Any]],
    *,
    clean_key: str,
    endpoint: str,
    deadline: float,
) -> OCRExtractionOutcome:
    all_page_words: list[list[tuple]] = []
    all_text_parts: list[str] = []

    for page_info in rendered_pages:
        remaining = deadline - time.monotonic()
        if remaining <= 2.0:
            raise httpx.ReadTimeout("OCR wall-clock budget exceeded")
        resp = client.post(
            endpoint,
            timeout=remaining,
            headers={
                "Authorization": f"Bearer {clean_key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            json={
                "input": [
                    {
                        "type": "image_url",
                        "url": f"data:{page_info['mime']};base64,{page_info['b64']}",
                    }
                ],
                "merge_levels": ["word"],
            },
        )
        if resp.status_code != 200:
            return _http_error_outcome(resp.status_code, stage="cv_ocr")

        try:
            payload = resp.json()
        except ValueError:
            return OCRExtractionOutcome(
                succeeded=False,
                error_code="invalid_response",
                user_message=(
                    "NVIDIA OCR returned an unreadable response. "
                    "The original PDF is preserved — please enter details manually."
                ),
            )

        detections = _extract_detections_from_response(payload)
        page_words, tokens = _detections_to_word_tuples(
            detections,
            page_width=page_info["page_width"],
            page_height=page_info["page_height"],
            img_width=page_info["img_width"],
            img_height=page_info["img_height"],
        )
        all_page_words.append(page_words)
        if tokens:
            all_text_parts.append(" ".join(tokens))

    combined_text = "\n".join(all_text_parts).strip()
    if not combined_text or not any(all_page_words):
        return OCRExtractionOutcome(
            succeeded=False,
            error_code="empty_result",
            user_message=(
                "NVIDIA OCR did not detect readable purchase order text on this document. "
                "The original PDF is preserved — please enter details manually."
            ),
        )

    return OCRExtractionOutcome(
        succeeded=True,
        full_text=combined_text,
        page_words=all_page_words,
        engine_used=NVIDIA_OCR_MODEL,
    )


def run_nvidia_ocr_on_document(
    doc: pymupdf.Document,
    *,
    api_key: str,
    enabled: bool = True,
    timeout_seconds: float = DEFAULT_OCR_TIMEOUT_SECONDS,
    vlm_model: str = DEFAULT_NVIDIA_VLM_MODEL,
    vlm_endpoint: str = NVIDIA_VLM_ENDPOINT,
    cv_endpoint: str = NVIDIA_OCR_ENDPOINT,
) -> OCRExtractionOutcome:
    """Render up to MAX_OCR_PAGES pages as compact JPEGs and extract JSON / OCR words via NVIDIA."""
    clean_key = (api_key or "").strip()
    if not enabled or not clean_key:
        return OCRExtractionOutcome(
            succeeded=False,
            error_code="not_configured",
            user_message=(
                "NVIDIA OCR is not enabled or missing an API key on the server. "
                "The original PDF is preserved — please enter the purchase order details manually."
            ),
        )

    rendered_pages = _render_pdf_pages_jpeg(doc)
    if not rendered_pages:
        return OCRExtractionOutcome(
            succeeded=False,
            error_code="empty_pdf",
            user_message="No PDF pages available for OCR processing.",
        )

    primary_model = (vlm_model or DEFAULT_NVIDIA_VLM_MODEL).strip()
    wall_budget = min(max(float(timeout_seconds), 4.0), MAX_WALL_CLOCK_OCR_SECONDS)
    deadline = time.monotonic() + wall_budget

    try:
        with httpx.Client(timeout=wall_budget) as client:
            user_content: list[dict[str, Any]] = [
                {
                    "type": "text",
                    "text": (
                        "Extract this Purchase Order into strict raw JSON matching the schema, "
                        "with exact item_name and count for every row:"
                    ),
                }
            ]
            for page_info in rendered_pages:
                user_content.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{page_info['mime']};base64,{page_info['b64']}"
                        },
                    }
                )

            vlm_resp = client.post(
                vlm_endpoint,
                timeout=max(deadline - time.monotonic(), 2.0),
                headers={
                    "Authorization": f"Bearer {clean_key}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json={
                    "model": primary_model,
                    "messages": [
                        {"role": "system", "content": MASTER_PO_OCR_PROMPT},
                        {"role": "user", "content": user_content},
                    ],
                    "temperature": 0.0,
                    "top_p": 0.7,
                    "max_tokens": 1500,
                    "stream": False,
                },
            )

            if vlm_resp.status_code in (401, 402, 403, 429):
                return _http_error_outcome(vlm_resp.status_code, stage="vlm")

            if vlm_resp.status_code == 200:
                try:
                    vlm_payload = vlm_resp.json()
                except ValueError:
                    vlm_payload = None

                if isinstance(vlm_payload, dict):
                    if "data" in vlm_payload and "text_detections" in str(vlm_payload.get("data")):
                        detections = _extract_detections_from_response(vlm_payload)
                        if detections:
                            page_words, tokens = _detections_to_word_tuples(
                                detections,
                                page_width=rendered_pages[0]["page_width"],
                                page_height=rendered_pages[0]["page_height"],
                                img_width=rendered_pages[0]["img_width"],
                                img_height=rendered_pages[0]["img_height"],
                            )
                            if page_words and tokens:
                                return OCRExtractionOutcome(
                                    succeeded=True,
                                    full_text=" ".join(tokens),
                                    page_words=[page_words],
                                    engine_used=NVIDIA_OCR_MODEL,
                                )

                    choices = vlm_payload.get("choices") or []
                    if choices and isinstance(choices[0], dict):
                        content = str(
                            ((choices[0].get("message") or {}).get("content")) or ""
                        ).strip()
                        parsed_structured = _parse_prompted_ocr_json(content)
                        if parsed_structured is not None:
                            return OCRExtractionOutcome(
                                succeeded=True,
                                structured_data=parsed_structured,
                                ocr_json=parsed_structured["ocr_json"],
                                engine_used=primary_model,
                            )

            logger.warning(
                "NVIDIA VLM attempt failed model=%s status=%s; trying CV fallback",
                primary_model,
                vlm_resp.status_code,
            )

            # Stage 2B: Fast fallback to NVIDIA Nemotron OCR CV endpoints when VLM fails cleanly
            if vlm_resp.status_code in (200, 400, 404, 422) and (deadline - time.monotonic()) > 2.5:
                cv_res = _run_cv_ocr(
                    client,
                    rendered_pages,
                    clean_key=clean_key,
                    endpoint=cv_endpoint,
                    deadline=deadline,
                )
                if (
                    not cv_res.succeeded
                    and cv_res.error_code == "http_404"
                    and cv_endpoint == NVIDIA_OCR_ENDPOINT
                    and (deadline - time.monotonic()) > 2.5
                ):
                    return _run_cv_ocr(
                        client,
                        rendered_pages,
                        clean_key=clean_key,
                        endpoint=NVIDIA_OCR_FALLBACK_ENDPOINT,
                        deadline=deadline,
                    )
                return cv_res

            return _http_error_outcome(vlm_resp.status_code, stage="vlm")

    except httpx.TimeoutException:
        return OCRExtractionOutcome(
            succeeded=False,
            error_code="timeout",
            user_message=(
                "NVIDIA OCR timed out while processing the document. "
                "The original PDF is preserved — please enter details manually."
            ),
        )
    except httpx.HTTPError:
        return OCRExtractionOutcome(
            succeeded=False,
            error_code="network_error",
            user_message=(
                "Unable to reach the NVIDIA OCR service right now. "
                "The original PDF is preserved — please enter details manually."
            ),
        )
