"""Pure optical OCR client using NVIDIA Nemotron OCR CV endpoints.

Responsible solely for Stage 2: rendering up to MAX_OCR_PAGES PDF pages as
compact JPEGs (<= 170 KB base64) and calling NVIDIA's dedicated OCR endpoint
(`https://ai.api.nvidia.com/v1/cv/nvidia/nemotron-ocr-v2`, fallback `v1`) to
obtain word bounding boxes and layout-ordered raw text.

Semantic structuring is intentionally separated into Stage 3 (deterministic
parser) and Stage 4 (`services/llm_extractor.py`).
"""

from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

import httpx
import pymupdf

logger = logging.getLogger(__name__)

NVIDIA_OCR_ENDPOINT = "https://ai.api.nvidia.com/v1/cv/nvidia/nemotron-ocr-v2"
NVIDIA_OCR_FALLBACK_ENDPOINT = "https://ai.api.nvidia.com/v1/cv/nvidia/nemotron-ocr-v1"
NVIDIA_OCR_MODEL = "nvidia/nemotron-ocr-v2"
MAX_OCR_PAGES = 2
MAX_BASE64_BYTES_PER_PAGE = 170_000
MAX_WALL_CLOCK_OCR_SECONDS = 22.0
DEFAULT_OCR_TIMEOUT_SECONDS = 22.0


@dataclass
class OCRExtractionOutcome:
    """Raw optical OCR output (word bounding boxes + layout text) without semantic inference."""

    succeeded: bool
    full_text: str = ""
    page_words: list[list[tuple]] = field(default_factory=list)
    engine_used: str | None = None
    error_code: str | None = None
    user_message: str | None = None


def is_nvidia_ocr_configured(config: Mapping[str, Any]) -> bool:
    """Return True only when NVIDIA OCR is explicitly enabled and an API key is present."""
    enabled = bool(config.get("NVIDIA_OCR_ENABLED", False))
    api_key = str(config.get("NVIDIA_API_KEY") or "").strip()
    return enabled and bool(api_key)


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
    """Extract text_detections list safely from NVIDIA Nemotron OCR JSON payload."""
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
    """Render a PDF page to compressed JPEG staying under NVIDIA inline size & RAM limits."""
    max_dim = max(float(page.rect.width or 595.0), float(page.rect.height or 842.0))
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


def _http_error_outcome(status_code: int) -> OCRExtractionOutcome:
    logger.warning("NVIDIA OCR upstream HTTP failure status=%s", status_code)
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


def _call_cv_endpoint(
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
        if remaining <= 1.5:
            raise httpx.ReadTimeout("NVIDIA OCR deadline exceeded")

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
            return _http_error_outcome(resp.status_code)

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
    endpoint: str = NVIDIA_OCR_ENDPOINT,
    deadline: float | None = None,
) -> OCRExtractionOutcome:
    """Stage 2: Render up to MAX_OCR_PAGES PDF pages as JPEGs and extract optical OCR text & boxes."""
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

    wall_budget = min(max(float(timeout_seconds), 4.0), MAX_WALL_CLOCK_OCR_SECONDS)
    active_deadline = deadline if deadline is not None else (time.monotonic() + wall_budget)

    try:
        with httpx.Client(timeout=wall_budget) as client:
            res = _call_cv_endpoint(
                client,
                rendered_pages,
                clean_key=clean_key,
                endpoint=endpoint,
                deadline=active_deadline,
            )
            if (
                not res.succeeded
                and res.error_code == "http_404"
                and endpoint == NVIDIA_OCR_ENDPOINT
                and (active_deadline - time.monotonic()) > 2.0
            ):
                return _call_cv_endpoint(
                    client,
                    rendered_pages,
                    clean_key=clean_key,
                    endpoint=NVIDIA_OCR_FALLBACK_ENDPOINT,
                    deadline=active_deadline,
                )
            return res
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
