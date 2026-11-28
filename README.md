# PEP Procurement Hub

**Candidate:** Harshkumar Gupta  
**Admission Number:** 22JE0399  
**Repository:** `22JE0399_mCaffeine_FDE`  
**Live URL:** https://pep-procurement-hub.onrender.com/

---

## 1. Objective & Implemented Scope

**PEP Procurement Hub** replaces PEP Brands' manual email-and-spreadsheet Purchase Order (PO) process with a server-enforced internal web application deployed on **Render** using **Flask**, **React + Vite + TypeScript + Tailwind CSS + shadcn/ui**, **Supabase PostgreSQL**, and private **Supabase Storage**.

- **Core A (Authentication, Authorization, Workflow & Audit History):** Complete. Session authentication with `bcrypt`, CSRF protection (`Flask-WTF`), server-side RBAC, `404` cross-creator IDOR isolation, self-approval block (including dual-role `lead1`), concurrency-safe state transitions (`DRAFT -> SUBMITTED -> APPROVED | REJECTED -> SUBMITTED`), and append-only audit history.
- **Core B (Deployment, Hosted Database, Object Storage, Health & Secrets):** Complete and live on Render + Supabase (`render.yaml`, `/health`, private `purchase-orders` bucket with short-lived signed URLs, `.env.example` with variable names only, and structured `X-Request-ID` logging).
- **Part 1 — PDF Reading:** **Level 1 and Level 2 complete, plus optional OCR.** Digital PDFs (`<= 5 MB`) extract PO number, date, vendor, printed total, and all line items (including wrapped descriptions) via coordinate-aware PyMuPDF parsing into an editable side-by-side review form. Unreadable/garbled PDFs attempt lightweight OCR (`services/ocr.py`) and fall back to a blank manual-entry form if OCR fails, while preserving the original PDF.

---

## 2. Test Logins

Seeded idempotently via `database/seed.py` (passwords configured via `DEMO_*_PASSWORD` environment variables):

| Username | Email | Role(s) | Default Dev Password | Purpose |
|---|---|---|---|---|
| `creator1` | `creator1@pepbrands.internal` | Creator | `PepCreator1!2026` | Upload, edit, and submit own POs |
| `creator2` | `creator2@pepbrands.internal` | Creator | `PepCreator2!2026` | Verify cross-creator isolation |
| `approver1` | `approver1@pepbrands.internal` | Approver | `PepApprover1!2026` | Approve or reject submitted POs |
| `lead1` | `lead1@pepbrands.internal` | Creator + Approver | `PepLead1!2026` | Verify self-approval is blocked |

> Production overrides these defaults via `DEMO_CREATOR1_PASSWORD`, `DEMO_CREATOR2_PASSWORD`, `DEMO_APPROVER1_PASSWORD`, and `DEMO_LEAD1_PASSWORD` in Render.

---

## 3. Architecture & Upload Request Journey

```mermaid
flowchart LR
    B[React + Vite SPA] -->|HTTPS + Cookie + X-CSRFToken| F[Flask + Gunicorn on Render]
    F -->|Auth & RBAC| A[services/authorization.py]
    F -->|Parse / OCR| P[services/pdf_parser.py + ocr.py]
    F -->|Private Upload / Signed URL| S[Supabase Storage: purchase-orders]
    F -->|ACID Tx + Unique PO #| D[(Supabase PostgreSQL)]
```

### Upload Request Journey (`POST /api/pos/upload`)
1. **Browser -> Flask Backend:** The React SPA submits a multipart PDF upload via `fetch` with the session cookie and `X-CSRFToken` header (`CSRFProtect`).
2. **Authentication & Authorization (`app.py`, `services/authorization.py`):** `@app.before_request` loads `g.current_user` from `session['user_id']`; `require_creator_role` enforces `is_creator=True` (`401` if unauthenticated on `/api/*`, `403` for non-creators).
3. **PDF Validation & Extraction (`services/pdf_parser.py`, `services/ocr.py`):** Verifies `<= 5 MB`, `%PDF-` magic bytes, unencrypted status, `<= 20` pages, and text-layer readability. Extracts header + line items (`extraction_method='text_layer'`), attempts OCR (`'ocr'`) if unreadable, or falls back to `'manual'`. Pre-checks normalized `po_number` for duplicates.
4. **Private Object Storage (`services/storage.py`):** Uploads raw PDF bytes to a randomized UUID path (`po-pdfs/YYYY/MM/<uuid>.pdf`) in the private `purchase-orders` Supabase Storage bucket.
5. **Database Persistence (`routes/purchase_orders.py`, `models.py`):** Inserts `PurchaseOrder` (`DRAFT`) and `POLineItem` rows in one PostgreSQL transaction. The DB-level `UNIQUE` constraint on normalized `po_number` rejects concurrent duplicates (`IntegrityError`), triggers `storage.delete_pdf()` cleanup, and returns `409` without exposing owner details.
6. **HTTP Response:** Returns serialized PO JSON (`201`) so the React SPA opens `/pos/<id>/review`. In production, Flask serves the compiled Vite bundle (`frontend/dist`) on the same origin (`services/spa.py`).

---

## 4. Readable vs. Unreadable PDF Detection & OCR Approach

`assess_text_readability()` (`services/pdf_parser.py`) avoids naive character-count checks by evaluating:
1. Minimum non-whitespace character count (`>= 25`).
2. Suspicious non-ASCII / Latin-1 glyph ratio (`> 5%` rejects garbled encodings such as `sample_4_garbled.pdf`).
3. Alphabetic word count, alphanumeric density (`>= 45%`), and PO domain keyword hits (`>= 2`).

**Optional OCR (`services/ocr.py`):**
- When `OCR_ENABLED=true`, unreadable pages (up to 2 pages) are rendered at 200 DPI with `pymupdf` and sent over HTTPS to OCR.space Engine 2 (`isTable=true`), keeping Render's 512 MB RAM container free of heavy local ML libraries.
- `parse_ocr_tab_text()` maps boxed-grid headers and `Sr.` tables (`extraction_method='ocr'`).
- **Validation & Failure Modes:** OCR output enters as `DRAFT` and runs through every `services/validation.py` check (`qty * unit_price = line_total`, `sum(lines) = document_total` within `₹1.00`, and DB duplicate check) to catch digit misreads (`0`/`O`, decimal shifts). If OCR is disabled, rate-limited, times out, or returns unparseable text, the system falls back to `extraction_method='manual'` with a blank form and preserved original PDF.

---

## 5. Authorization Rules & Status Code Decisions

All rules execute server-side regardless of UI state:

| Rule | HTTP | Code Location |
|---|---|---|
| Unauthenticated `/api/*` request | `401` | `login_required_api` (`services/authorization.py`) |
| Non-approver calling approve/reject | `403` | `require_approver_role` (`services/authorization.py`) |
| Self-approval/rejection (including `lead1`) | `403` | `get_authorized_po_for_decision` (`services/authorization.py`) & `WHERE creator_id != user.id` (`services/workflow.py`) |
| Approver modifying another creator's PO | `403` | `get_authorized_po_for_creator_mutation` (`services/authorization.py`) |
| Creator accessing another creator's PO/PDF/history | `404` | `get_authorized_po_for_view` (`services/authorization.py`) — `404` chosen over `403` to prevent IDOR enumeration |
| Invalid state transition / locked PO / concurrent approval | `409` | Conditional `UPDATE ... WHERE id=? AND status=?` (`services/workflow.py`) |
| Blank rejection reason / math or field validation error | `400` | `reject_po`, `submit_po` (`services/workflow.py`, `services/validation.py`) |

- **Design Assumptions:** Approvers may view `SUBMITTED` POs plus POs they personally decided (read-only), never other creators' private `DRAFT`s. Header-only POs with 0 line items may be submitted if header fields are complete and explicitly display **`Line items not checked`**.

---

## 6. Key Technical Decisions & Stack

- **Frontend:** React 19, Vite, TypeScript, Tailwind CSS v4, shadcn/ui-pattern Radix primitives, Lucide React, and Sonner (Light/Dark/System themes). Built from scratch (no starter template).
- **Backend & Persistence:** Python, Flask 3.1, Gunicorn, SQLAlchemy 2.1, `psycopg2-binary`, `bcrypt`, `Flask-WTF`, PyMuPDF (`pymupdf`), and `httpx` against Supabase PostgreSQL and private Supabase Storage (`SIGNED_URL_TTL_SECONDS=300`).
- **Money & Dates:** Monetary amounts stored as `BIGINT` integer paise (`1 INR = 100 paise`) with `Decimal` (`ROUND_HALF_UP`) math, never floats. Dates stored as SQL `DATE` (`YYYY-MM-DD`) and rendered as `DD-MM-YYYY` (timestamps in UTC, displayed in IST).
- **Normalized PO Uniqueness:** `normalize_po_number` trims/collapses whitespace and uppercases; empty strings map to `NULL` so multiple incomplete manual drafts can coexist while non-empty PO numbers remain globally unique.
- **HTTPS API CSRF:** `WTF_CSRF_SSL_STRICT = False` in `config.py` allows `curl`/API clients over HTTPS to authenticate using `X-CSRFToken` without requiring a browser `Referer` header, while missing or invalid tokens still return `400`.

---

## 7. Local Setup & Verification

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # Populate Supabase, SECRET_KEY, and demo passwords
python -m database.seed
python -m pytest -v

# Optional frontend rebuild (compiled bundle is already tracked in frontend/dist/)
cd frontend && npm ci && npm run build && cd ..
gunicorn --bind 0.0.0.0:5000 "app:create_app()"
```

- **Local Automated Suite (`python -m pytest -v`):** **36 passed**, **0 failed**, **5 skipped** (live tests skip when `LIVE_BASE_URL` is unset).
- **Live Render E2E Suite (`LIVE_BASE_URL=https://pep-procurement-hub.onrender.com python -m pytest tests/test_live_e2e.py -v`):** **5 passed**, **0 failed**, **0 skipped** (covering `/health`, all 4 logins, all 4 sample PDF workflows, RBAC/IDOR, concurrent approvals, signed PDF URLs, and Playwright desktop/mobile UI).
- **CI:** GitHub Actions (`.github/workflows/ci.yml`) runs `pytest` and `frontend` `tsc -b && npm run build` on every push to `main`.

---

## 8. Known Limitations, Free-Tier Gotchas & Future Work

- **Free-Tier Behavior:** Render free tier sleeps after inactivity (~30–60 s cold start) and caps RAM at 512 MB. Supabase free projects auto-pause after ~7 days of inactivity (restore from the Supabase dashboard if `/health` returns `503`).
- **OCR Limits:** Free OCR.space processing caps at 2 rendered pages per upload, can hit public rate limits, and sends scanned pages over HTTPS to an external API.
- **Next Steps:** Move OCR to a private self-hosted worker, add multi-currency FX conversion, and send email/Slack alerts on rejection or approval.

---

## 9. AI Transcript

Unedited AI development transcripts are stored in [`ai-session/`](ai-session/README.md).
