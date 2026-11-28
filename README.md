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
- **Part 1 — PDF Reading (3-Stage Hybrid Pipeline):** **Level 1 and Level 2 complete, plus consented NVIDIA OCR fallback.** Digital PDFs (`<= 5 MB`) extract PO number, date, vendor, printed total, and all line items (including wrapped descriptions) via Stage 1 coordinate-aware PyMuPDF parsing (`services/pdf_parser.py`). When PyMuPDF detects an unreadable/garbled text layer (or incomplete structured layout), the PO opens with the original PDF preserved and offers an explicit user-consented **Stage 2 — Prompted NVIDIA OCR-to-JSON (`services/ocr_service.py`)** or **Stage 3 — Manual Entry** fallback.
- **Optional Enterprise Enhancements (Strict Assignment Precedence Preserved):**
  - **Draft-Only Soft Deletion (`DELETE /api/pos/<id>`):** Creators can soft-delete only their own unsubmitted `DRAFT` POs (preserving DB `po_number` uniqueness, PDF files, and audit logs). `SUBMITTED` deletion/withdrawal, `REJECTED` deletion (preserving fix-and-resubmit on the same record), and `APPROVED` changes remain strictly blocked (`409`).
  - **Employee Access Request & Administrator Role (`admin1`):** External onboarding via `/request-access` (`POST /api/access-requests`) and isolated governance console (`/admin`) for approving/rejecting requests, assigning `Creator` / `Approver` / `Lead` roles, toggling active state with session invalidation, and viewing append-only `admin_audit_history`. Administrators cannot override financial validations, self-approval blocks, or PO lifecycle rules.

---

## 2. Test Logins

Seeded idempotently via `database/seed.py` (passwords configured via `DEMO_*_PASSWORD` environment variables):

| Username | Email | Role(s) | Default Dev Password | Purpose |
|---|---|---|---|---|
| `creator1` | `creator1@pepbrands.internal` | Creator | `PepCreator1!2026` | Upload, edit, and submit own POs |
| `creator2` | `creator2@pepbrands.internal` | Creator | `PepCreator2!2026` | Verify cross-creator isolation |
| `approver1` | `approver1@pepbrands.internal` | Approver | `PepApprover1!2026` | Approve or reject submitted POs |
| `lead1` | `lead1@pepbrands.internal` | Creator + Approver | `PepLead1!2026` | Verify self-approval is blocked |
| `admin1` *(Optional)* | `admin1@pepbrands.internal` | Administrator | `PepAdmin1!2026` | Onboarding requests, role assignment & employee status (no PO approval rights) |

> Production overrides these defaults via `DEMO_CREATOR1_PASSWORD`, `DEMO_CREATOR2_PASSWORD`, `DEMO_APPROVER1_PASSWORD`, `DEMO_LEAD1_PASSWORD`, and `DEMO_ADMIN1_PASSWORD` in Render. Mandatory test accounts (`creator1`, `creator2`, `approver1`, `lead1`) are protected against accidental deactivation or role stripping.

---

## 3. Architecture & Upload Request Journey

```mermaid
flowchart LR
    B[React + Vite SPA] -->|HTTPS + Cookie + X-CSRFToken| F[Flask + Gunicorn on Render]
    F -->|Auth & RBAC| A[services/authorization.py]
    F -->|Stage 1 PyMuPDF| P[services/pdf_parser.py]
    F -->|Stage 2 Consented OCR| O[services/ocr_service.py -> NVIDIA Nemotron]
    F -->|Private Upload / Signed URL| S[Supabase Storage: purchase-orders]
    F -->|ACID Tx + Unique PO #| D[(Supabase PostgreSQL)]
```

### Upload Request Journey (`POST /api/pos/upload` & `POST /api/pos/<id>/ocr`)
1. **Browser -> Flask Backend:** The React SPA submits a multipart PDF upload via `fetch` with the session cookie and `X-CSRFToken` header (`CSRFProtect`).
2. **Authentication & Authorization (`app.py`, `services/authorization.py`):** `@app.before_request` loads `g.current_user` from `session['user_id']`; `require_creator_role` enforces `is_creator=True` (`401` if unauthenticated on `/api/*`, `403` for non-creators).
3. **Stage 1 — PyMuPDF Validation & Extraction (`services/pdf_parser.py`):** Verifies `<= 5 MB`, `%PDF-` magic bytes, unencrypted status, `<= 20` pages, and text-layer readability. Extracts header + line items (`Text Layer — PyMuPDF`). Unreadable PDFs (`sample_4_garbled.pdf`) never auto-send document images externally; they save safely as `Manual Entry` drafts while pre-checks still enforce normalized `po_number` uniqueness.
4. **Private Object Storage (`services/storage.py`):** Uploads raw PDF bytes to a randomized UUID path (`po-pdfs/YYYY/MM/<uuid>.pdf`) in the private `purchase-orders` Supabase Storage bucket.
5. **Stage 2 / Stage 3 on Review (`POReviewPage.tsx`, `POST /api/pos/<id>/ocr`):** For unreadable PDFs, the UI presents an explicit consent prompt (**Extract using OCR** vs **Enter details manually**). Only with `consent: true` does `services/ocr_service.py` render up to 2 pages at 200 DPI and prompt NVIDIA NIM Multimodal VLM (`nvidia/nemotron-3.5-super-vl-120b-a12b` on `integrate.api.nvidia.com/v1/chat/completions`, with `nvidia/nemotron-ocr-v2` CV fallback) using `MASTER_PO_OCR_PROMPT` to return compatible structured JSON containing `po_number`, `po_date`, `vendor_name`, `document_total`, and `line_items` (`sku`, `item_name`, `count`, `unit_price`, `line_total`). Disabled, missing-key, timed-out, or rate-limited OCR calls preserve the PDF and fall back to Stage 3 `Manual Entry`. Even after manual entry or NVIDIA OCR scanning, creators retain full inline editability over all header fields, item names, and item counts (plus **View/Download JSON**, **Re-run NVIDIA OCR**, and **Scan with NVIDIA OCR**) anytime before approval or after rejection.
6. **Database Persistence (`routes/purchase_orders.py`, `models.py`):** Inserts/updates `PurchaseOrder` (`DRAFT`) and `POLineItem` rows in one PostgreSQL transaction. Both PyMuPDF and NVIDIA OCR outputs pass identical `services/validation.py` checks (`₹1.00` tolerance) and DB `UNIQUE` `po_number` enforcement (`409` on duplicates without exposing creator details).
7. **HTTP Response:** Returns serialized PO JSON (`201` on upload, `200` on review/OCR) so the React SPA renders `/pos/<id>/review` from the Vite bundle (`frontend/dist`) served on the same origin (`services/spa.py`).

---

## 4. Readable vs. Unreadable PDF Detection & OCR Approach

`assess_text_readability()` (`services/pdf_parser.py`) avoids naive character-count checks by evaluating:
1. Minimum non-whitespace character count (`>= 25`).
2. Suspicious non-ASCII / Latin-1 glyph ratio (`> 5%` rejects garbled encodings such as `sample_4_garbled.pdf`).
3. Alphabetic word count, alphanumeric density (`>= 45%`), and PO domain keyword hits (`>= 2`).

**Stage 2 — Prompted NVIDIA OCR-to-JSON (`services/ocr_service.py`):**
- **Trigger & Consent:** Invoked strictly via `POST /api/pos/<id>/ocr` (`consent: true`) when Stage 1 (`assess_text_readability`) finds an unreadable text layer. Digital PDFs, financial mismatches, duplicate POs, and invalid/encrypted files never trigger NVIDIA OCR.
- **Master Prompt & Direct Compatible JSON Schema:** Sends up to `MAX_OCR_PAGES = 2` (adaptively compressed JPEGs kept under `170 KB` base64 per page to respect NVIDIA NVCF inline size limits) with `MASTER_PO_OCR_PROMPT` (`temperature=0.0`) to `https://integrate.api.nvidia.com/v1/chat/completions` (`NVIDIA_VLM_MODEL`, default `nvidia/nemotron-3.5-super-vl-120b-a12b`, with fallback to `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`). The prompt enforces raw JSON containing header fields (`po_number`, `po_date`, `vendor_name`, `document_total`) and `line_items` with **`item_name`** and **`count`** (`sku`, `unit_price`, `line_total`) directly compatible with our ingestion schema, strictly forbidding hallucinated values or silent math edits. If the VLM endpoint is unavailable, `ocr_service.py` falls back automatically to `https://ai.api.nvidia.com/v1/cv/nvidia/nemotron-ocr-v2` (and `v1`) + PyMuPDF layout parsing. Also triggered on consent when PyMuPDF encounters complex digital PO tables with missing totals or zero extracted line items.
- **Privacy & External Transfer:** Uploaded PDFs are never sent externally until a creator explicitly chooses **Extract using OCR** after seeing the disclosure banner. `NVIDIA_API_KEY` stays backend-only (`NVIDIA_OCR_ENABLED`, `NVIDIA_OCR_TIMEOUT_SECONDS=25`, `NVIDIA_VLM_MODEL`) and is never exposed in browser JS, API payloads, logs, or `.env.example`.
- **Full Post-Scan Editing & Shared Validation:** After both **Manual Entry** and **NVIDIA OCR** scanning, creators retain full inline editability on every header field, `item_name`, `count` (`Count (Qty)`), `unit_price`, and `line_total`, can add/remove rows, inspect or download the compatible `.json`, switch between **Scan with NVIDIA OCR / Re-run NVIDIA OCR** and manual editing while `DRAFT` or `REJECTED`, and submit only after passing `services/validation.py` (`₹1.00` tolerance + DB duplicate check). Disabled keys, timeouts, `429` free-tier rate limits, upstream `5xx` errors, or garbled OCR output preserve the original PDF and fall back to `Manual Entry`.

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
| Non-admin calling `/admin` or `/api/admin/*` | `403` | `require_admin_role` (`services/authorization.py`) |
| Deleting non-DRAFT (`SUBMITTED`/`REJECTED`/`APPROVED`) or `/withdraw` | `409` | `soft_delete_draft_po` (`services/admin_service.py`) & `api_withdraw_po_blocked` (`routes/purchase_orders.py`) |
| Invalid state transition / locked PO / concurrent approval / duplicate request | `409` | Conditional `UPDATE ... WHERE id=? AND status=?` (`services/workflow.py`, `services/admin_service.py`) |
| Deactivated user session or pending applicant login | `401` | `load_current_user` (`services/authorization.py`), `_authenticate_user` (`routes/auth.py`) |
| Blank rejection reason / math or field validation error | `400` | `reject_po`, `submit_po`, `reject_access_request` (`services/workflow.py`, `services/admin_service.py`) |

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

- **Local Automated Suite (`python -m pytest -v`):** **53 passed**, **0 failed**, **6 skipped** (live tests skip when `LIVE_BASE_URL` is unset). Includes mocked 3-stage hybrid OCR (`tests/test_ocr.py`), DRAFT soft-delete + lifecycle lock + concurrency protections (`tests/test_po_deletion.py`), and onboarding / admin governance / deactivated session invalidation (`tests/test_admin_onboarding.py`).
- **Live Render E2E Suite (`LIVE_BASE_URL=https://pep-procurement-hub.onrender.com python -m pytest tests/test_live_e2e.py -v`):** Re-verified after deployment covering `/health`, all mandatory logins + `admin1`, digital & mismatch workflows, duplicate PO block, Sample 4 OCR/manual fallback, access-request onboarding + draft deletion, RBAC/IDOR, concurrent approvals, signed PDF URLs, and Playwright desktop/mobile UI.
- **CI:** GitHub Actions (`.github/workflows/ci.yml`) runs `pytest` and `frontend` `npm run build` (`tsc -b && vite build`) on every push to `main`.

---

## 8. Known Limitations, Free-Tier Gotchas & Future Work

- **Free-Tier Behavior:** Render free tier sleeps after inactivity (~30–60 s cold start) and caps RAM at 512 MB. Supabase free projects auto-pause after ~7 days of inactivity (restore from the Supabase dashboard if `/health` returns `503`).
- **NVIDIA OCR Limits & External Data:** Free-tier NVIDIA API keys enforce rate/credit quotas (`429`/`402`), processing is bounded to the first 2 PDF pages (`MAX_OCR_PAGES = 2`) to prevent worker timeouts, and consented OCR transmits rendered page images externally to `integrate.api.nvidia.com` / `ai.api.nvidia.com`. When `NVIDIA_API_KEY` is unset or `NVIDIA_OCR_ENABLED=false`, OCR cleanly defaults to unavailable/manual fallback.
- **Next Steps:** Configure production `NVIDIA_API_KEY` on Render for live scanned-PO testing, add multi-page OCR batching or self-hosted OCR workers for sensitive documents, and add email/Slack notifications.

---

## 9. AI Transcript

Unedited AI development transcripts are stored in [`ai-session/`](ai-session/README.md).
