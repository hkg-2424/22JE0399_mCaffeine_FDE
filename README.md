# PEP Procurement Hub

**Candidate:** Harshkumar Gupta  
**Admission Number:** 22JE0399  
**Repository:** `22JE0399_mCaffeine_FDE`  
**Live URL:** _Pending final Render deployment (configure env vars via [docs/deployment_guide.md](docs/deployment_guide.md))_

---

## 1. Project Objective & Scope Completed

**PEP Procurement Hub** replaces PEP Brands' manual email-and-spreadsheet Purchase Order (PO) process with a server-enforced web application built on Python, Flask, PostgreSQL (Supabase), and private object storage (Supabase Storage).

- **Core A (Authentication, Authorization, Workflow & Audit History):** Complete. Server-enforced RBAC, IDOR isolation, self-approval block (including dual-role `lead1`), concurrency-safe state transitions (`DRAFT -> SUBMITTED -> APPROVED | REJECTED -> SUBMITTED`), and append-only audit history.
- **Core B (Persistence, Private Storage, Health, Logging & Deployment Config):** Complete in code (`render.yaml`, `/health`, Supabase Storage REST client, `.env.example`, centralized error handlers & request-ID logging). Public cloud URL requires setting Supabase & Render environment variables per [docs/deployment_guide.md](docs/deployment_guide.md).
- **Part 1 — PDF Reading:** **Level 1 and Level 2 complete.** Digital PDFs (`<= 5 MB`) have header fields, printed totals, and multi-line wrapped line items extracted via coordinate-aware PyMuPDF parsing into an editable review form with server-side financial validation (`₹1.00` tolerance) and global PO-number duplicate protection. Unreadable/garbled PDFs trigger a clear manual-entry fallback while preserving the original PDF.
- **Optional OCR:** Intentionally omitted (carries zero screening marks; see Section 6 for how OCR would integrate).

---

## 2. Demonstration Logins

Seeded idempotently via `database/seed.py` (passwords configurable via environment variables):

| Username | Email | Roles | Default Dev/Demo Password | Purpose |
|---|---|---|---|---|
| `creator1` | `creator1@pepbrands.internal` | Creator | `PepCreator1!2026` | Upload, edit, submit own POs |
| `creator2` | `creator2@pepbrands.internal` | Creator | `PepCreator2!2026` | Verify cross-creator PO isolation |
| `approver1` | `approver1@pepbrands.internal` | Approver | `PepApprover1!2026` | Approve/reject submitted POs |
| `lead1` | `lead1@pepbrands.internal` | Creator + Approver | `PepLead1!2026` | Verify self-approval is blocked |

> Set `DEMO_CREATOR1_PASSWORD`, `DEMO_CREATOR2_PASSWORD`, `DEMO_APPROVER1_PASSWORD`, and `DEMO_LEAD1_PASSWORD` in Render before seeding production.

---

## 3. Architecture & Upload Request Journey

```mermaid
flowchart LR
    B[React + Vite SPA in Browser] -->|HTTPS + Session Cookie + CSRF| F[Flask + Gunicorn]
    F -->|Auth & RBAC| A[services/authorization.py]
    F -->|Validate & Extract| P[services/pdf_parser.py]
    F -->|Private Upload / Signed URL| S[Supabase Storage: purchase-orders]
    F -->|ACID Tx + Unique Constraint| D[(Supabase PostgreSQL)]
```

### Actual Upload Request Journey (`POST /api/pos/upload`)
1. **Browser -> Flask Backend:** The React SPA submits a multipart PDF upload via `fetch` with session cookie and `X-CSRFToken` header (`Flask-WTF` `CSRFProtect`).
2. **Authentication & Authorization (`app.py`, `services/authorization.py`):** `@app.before_request` resolves `g.current_user` from `session['user_id']`; `require_creator_role` verifies `is_creator=True` (`403` otherwise; `401` if unauthenticated on `/api/*`).
3. **PDF Validation & Parsing (`services/pdf_parser.py`):** Verifies `<= 5 MB`, `%PDF-` header, unencrypted status, `<= 20` pages, and text-layer readability. Extracts header + line items (`extraction_method='text_layer'`) or flags unreadable PDFs (`extraction_method='manual'`). Performs a pre-check for duplicate normalized `po_number`.
4. **Private Object Storage (`services/storage.py`):** Uploads raw PDF bytes to a randomized UUID path (`po-pdfs/YYYY/MM/<uuid>.pdf`) inside the private `purchase-orders` Supabase Storage bucket.
5. **Database Persistence (`routes/purchase_orders.py`, `models.py`):** Inserts `PurchaseOrder` (`DRAFT`) and `POLineItem` rows in one PostgreSQL transaction. The DB-level `UNIQUE` constraint on normalized `po_number` rejects concurrent duplicates (`IntegrityError`), triggers `storage.delete_pdf()` cleanup, and returns `409` without leaking owner details.
6. **HTTP Response:** Returns serialized PO JSON (`201`) so React navigates to `/pos/<id>/review`. In production, Flask serves the compiled Vite bundle (`frontend/dist`) on the same origin (`services/spa.py`).

---

## 4. Database, Storage & Data Conventions

- **PostgreSQL Schema (`models.py`, `database/schema.sql`):** `users`, `purchase_orders`, `po_line_items`, `po_action_history`.
- **Money:** Stored as `BIGINT` integer paise (`1 INR = 100 paise`); arithmetic uses Python `Decimal` (`ROUND_HALF_UP`), never floats.
- **Dates & Timestamps:** Stored as SQL `DATE` (`YYYY-MM-DD`) and `TIMESTAMPTZ` (UTC); displayed in UI as `DD-MM-YYYY` and `IST`.
- **PO Number Normalization:** `normalize_po_number` trims/collapses whitespace and uppercases before persistence; empty strings become `NULL` so multiple incomplete manual drafts can coexist while non-empty PO numbers remain globally unique.
- **Private PDF Access:** `SUPABASE_SERVICE_ROLE_KEY` stays server-side. Authorized requests generate short-lived signed URLs (`SIGNED_URL_TTL_SECONDS=300`) after server-side ownership/role verification.

---

## 5. Authorization Design & HTTP Status Decisions

All rules live server-side in `services/authorization.py` and `services/workflow.py`:

| Rule | Status | Implementation Location |
|---|---|---|
| Unauthenticated `/api/*` request | `401` | `login_required_api` (`services/authorization.py`) |
| Non-approver calling approve/reject | `403` | `require_approver_role` (`services/authorization.py`) |
| Self-approval/rejection (including `lead1`) | `403` | `get_authorized_po_for_decision` (`services/authorization.py`) & `WHERE creator_id != user.id` (`services/workflow.py`) |
| Approver attempting to edit another creator's PO | `403` | `get_authorized_po_for_creator_mutation` (`services/authorization.py`) |
| Creator accessing another creator's PO/PDF/history | `404` | `get_authorized_po_for_view` (`services/authorization.py`) — returns `404` instead of `403` to prevent IDOR enumeration |
| Invalid state transition / concurrent lock conflict | `409` | Conditional `UPDATE ... WHERE id=? AND status=?` in `services/workflow.py` |
| Blank rejection reason / validation failure | `400` | `reject_po`, `submit_po` (`services/workflow.py`, `services/validation.py`) |

- **Design Assumption (Approver Read Access):** Approvers can view all `SUBMITTED` POs plus POs they personally approved or rejected (read-only), while private `DRAFT`s of other creators remain inaccessible (`404`).
- **Design Assumption (Header-Only POs):** A PO with zero line items can be submitted if header fields are complete, and explicitly displays **`Line items not checked`** rather than claiming financial validation passed.

---

## 6. Readable vs. Unreadable PDF Detection & OCR Roadmap

`assess_text_readability` (`services/pdf_parser.py`) avoids naive character-count checks by inspecting:
1. Minimum non-whitespace character count (`>= 25`).
2. Suspicious non-ASCII / Latin-1 glyph ratio (`> 5%` rejects garbled font encodings like `sample_4_garbled.pdf`).
3. Alphabetic word count, alphanumeric density (`>= 45%`), and PO domain keyword hits (`>= 2`).

Unreadable/scanned PDFs retain the original file in private storage and open a blank manual-entry form (`extraction_method='manual'`).

**Adding OCR Later:** Render unreadable pages at 300 DPI via `pymupdf.Page.get_pixmap(dpi=300)`, run Tesseract/PaddleOCR in a worker (avoiding Render's 512 MB RAM spike), feed OCR text lines into the existing parser, tag `extraction_method='ocr'`, and enforce the exact same `services/validation.py` checks to catch `0`/`O` or decimal-point misreads.

---

## 7. Local Setup & Testing

```bash
# Backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # Fill in local or Supabase values
python -m database.seed
python -m pytest -v

# Frontend (compiled into frontend/dist and served by Flask)
cd frontend && npm ci && npm run build && cd ..
gunicorn --bind 0.0.0.0:5000 "app:create_app()"
```

- **Libraries & Starter Templates:** Built from scratch (no starter template) using Flask 3.1, SQLAlchemy 2.1, `psycopg2-binary`, `bcrypt`, `Flask-WTF`, `PyMuPDF`, `httpx`, `gunicorn`, `pytest`, React 19 + Vite + TypeScript, Tailwind CSS v4, Radix/shadcn-pattern UI primitives, Lucide React, and Sonner (supporting Light, Dark, and System themes).
- **Testing Summary:** Automated `pytest` suite (`32` tests in `tests/`) covers auth, CSRF, RBAC/IDOR, self-approval, atomic concurrency, validation, `₹1.00` tolerance, `/health` DB failure (`503`), React SPA asset serving, `/api/pos/<id>/reextract`, all 4 reference PDFs, and independently generated synthetic PDFs.

---

## 8. Known Limitations, Free-Tier Gotchas & Future Work

- **Free-Tier Behavior:** Render free tier sleeps after idle (~30–60 s cold start) and caps RAM at 512 MB; Supabase free projects auto-pause after ~7 days of inactivity (restore from Supabase dashboard if `/health` returns `503`).
- **OCR:** Deferred; scanned or garbled-font PDFs require manual entry.
- **Next Improvements:** Async OCR worker queue, multi-currency FX conversion, and email/Slack notifications on rejection/approval.

---

## 9. AI Usage & Transcript

Full unedited AI transcripts are stored in [`ai-session/`](ai-session/README.md) (Antigravity primary development session export + initial ChatGPT planning disclosure).
