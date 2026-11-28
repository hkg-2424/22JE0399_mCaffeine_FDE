# PEP Procurement Hub

**Candidate:** Harshkumar Gupta  
**Admission Number:** `22JE0399`  
**Live Application:** https://pep-procurement-hub.onrender.com/  
**GitHub Repository:** https://github.com/hkg-2424/22JE0399_mCaffeine_FDE  

---

## 1. Business Problem & Implemented Solution

PEP Brands' brand and operations teams previously handled Purchase Orders (POs) through emailed PDFs, manual re-entry into shared spreadsheets, and informal WhatsApp/email approvals—leading to line-math mistakes, duplicate PO entries/payments, self-approval control gaps, lost files, and no reliable audit trail.

**PEP Procurement Hub** replaces that workflow with a server-enforced web application deployed on **Render** (`Flask` + `React/Vite` single-origin bundle), **Supabase PostgreSQL**, and private **Supabase Storage**.

### Compulsory Assignment Scope Completed
- **Core A (Complete):** Password-hashed (`bcrypt`) authentication, CSRF protection (`Flask-WTF`), strict server-side RBAC, cross-creator `404` isolation, self-approval block (`lead1`), concurrency-safe workflow (`DRAFT -> SUBMITTED -> APPROVED | REJECTED -> SUBMITTED`), mandatory rejection reasons, and append-only `POActionHistory`.
- **Core B (Complete):** Public Render deployment (`render.yaml`), hosted Supabase PostgreSQL with database `UNIQUE(po_number)` constraint, private `purchase-orders` Supabase Storage bucket with short-lived signed URLs (`300s`), `/health` DB readiness probe (`200` / `503`), structured request logging (`X-Request-ID`), and `.env.example` with variable names only.
- **Part 1 — PDF Reading Levels 1 & 2 (Complete):** Up to `5 MB` PDF validation (`%PDF-`, unencrypted, `<= 20` pages), header metadata extraction (L1), full multi-line item table extraction (L2), deterministic currency/date normalization, integer-paise line/PO math checks (`±₹1.00`), global duplicate checks, editable review form, and manual entry fallback.

### Optional Extensions (Beyond Compulsory Requirements)
1. **Separated Hybrid AI Extraction Fallback:** Consented **NVIDIA Nemotron OCR (`nemotron-ocr-v2`)** -> **Deterministic Layout Parser** -> **Secondary Text LLM (`nvidia/nemotron-3.5-lightning-30b-a3b`)** for scanned/garbled PDFs, with raw OCR caching and prompt-injection guards.
2. **DRAFT-Only Soft Deletion (`DELETE /api/pos/<id>`):** Creators can archive their own unsubmitted `DRAFT` POs while keeping `SUBMITTED` edits/withdrawals, `REJECTED` deletion, and `APPROVED` changes strictly blocked (`409`), preserving `po_number` uniqueness, PDFs, and audit logs.
3. **Administrator Role & Employee Onboarding (`/request-access`, `/admin`):** Public self-service onboarding requests and an `admin1` console to approve/reject requests, assign roles, toggle active status (invalidating active sessions), and view `AdminAuditHistory`—without any bypass of PO financial or self-approval controls.

---

## 2. Verified Test Logins

Seeded idempotently via `database/seed.py` from `DEMO_*_PASSWORD` environment variables (matching the live Render deployment):

| Username | Email | Role(s) | Verified Disposable Password | Verification Purpose |
|---|---|---|---|---|
| `creator1` | `creator1@pepbrands.internal` | Creator | `Creator1Demo@2026` | Upload, extract, edit, and submit own POs |
| `creator2` | `creator2@pepbrands.internal` | Creator | `Creator2Demo@2026` | Verify cross-creator isolation (`404`) |
| `approver1` | `approver1@pepbrands.internal` | Approver | `Approver1Demo@2026` | Approve/reject submitted POs; blocked from edits (`403`) |
| `lead1` | `lead1@pepbrands.internal` | Creator + Approver | `Lead1Demo@2026` | Verify self-approval/rejection is blocked (`403`) |
| `admin1` *(Optional)* | `admin1@pepbrands.internal` | Administrator | `PepAdmin1!2026` | Review `/request-access`, manage roles/status (cannot approve POs) |

> Compulsory demo accounts (`creator1`, `creator2`, `approver1`, `lead1`) are protected against deactivation or role removal (`PROTECTED_ASSIGNMENT_USERNAMES` in `services/admin_service.py`). Default fallbacks inside `config.py` are overridden by the live deployment's environment variables listed above.

---

## 3. Architecture & Upload Request Journey

```mermaid
flowchart LR
    U[React 19 + Vite SPA] -->|HTTPS Cookie + X-CSRFToken| R[Flask 3.1 + Gunicorn on Render]
    R -->|Session + RBAC| A[services/authorization.py]
    R -->|Stage 1 PyMuPDF| P[services/pdf_parser.py]
    R -->|Stage 2 OCR on Consent| O[services/ocr_service.py: nemotron-ocr-v2]
    R -->|Stage 4 Text LLM if Stage 3 incomplete| L[services/llm_extractor.py: nemotron-3.5-lightning-30b-a3b]
    R -->|Private Bucket + Signed URL| S[Supabase Storage: purchase-orders]
    R -->|ACID Tx + Unique PO #| D[(Supabase PostgreSQL)]
```

1. **Browser -> Backend (`PdfUploadDropzone.tsx` -> `POST /api/pos/upload`):** React sends multipart PDF bytes with the `HttpOnly` session cookie and `X-CSRFToken` header (`CSRFProtect`).
2. **Auth & Role Guard (`app.py`, `services/authorization.py`):** `@app.before_request` runs `load_current_user()` (clearing deactivated sessions); `require_creator_role` enforces `is_creator=True`.
3. **Stage 1 Validation & PyMuPDF Parse (`services/pdf_parser.py`):** Validates `<= 5 MB`, `%PDF-` header, non-encrypted PDF, `<= 20` pages. Digital readable PDFs extract header + line items (`Text Layer — PyMuPDF`). Duplicate PO numbers are checked (`409` without leaking owner details). Unreadable/garbled PDFs do **not** call external APIs automatically; they open as `Manual Entry` drafts.
4. **Private Object Storage (`services/storage.py`):** Raw PDF bytes upload to a UUID object key (`po-pdfs/YYYY/MM/<uuid>.pdf`) inside private Supabase Storage (`purchase-orders`).
5. **Consented Stages 2 -> 3 -> 4 (`POReviewPage.tsx` -> `POST /api/pos/<id>/ocr`):** For unreadable PDFs, the creator chooses between manual entry and consented external AI extraction (one consent covers both external stages):
   - **Stage 2 (`services/ocr_service.py`):** Renders up to `2` pages as JPEGs (`<= 170 KB` base64/page) to `ai.api.nvidia.com/v1/cv/nvidia/nemotron-ocr-v2` (fallback `v1`), caching word bounding boxes and layout text on `PurchaseOrder` (`ocr_cached_text`, `ocr_cached_words_json`) so re-parsing avoids duplicate OCR calls.
   - **Stage 3 (`_extract_structured_po_from_page_words`):** Runs deterministic coordinate-aware parsing on OCR words (`nvidia_ocr`). Complete extractions bypass the text LLM entirely.
   - **Stage 4 (`services/llm_extractor.py`):** Invoked only when Stage 3 fails/incomplete, sending cached layout text wrapped in `<UNTRUSTED_OCR_DOCUMENT>` anti-injection delimiters to `nvidia/nemotron-3.5-lightning-30b-a3b`. Strict JSON validation rejects malformed outputs, forbids inventing missing values (`null` returned), and preserves printed financial discrepancies for deterministic checks (`nvidia_ocr_llm`).
   - **Manual Entry Fallback:** If OCR/LLM is disabled, unconfigured, rate-limited (`429`), out of credits (`402`), timed out (`22s` wall-clock cap), or invalid JSON, the original PDF stays stored, a non-blocking warning appears, and manual editing/submission continues normally.
6. **Database Commit & Response (`routes/purchase_orders.py`, `services/workflow.py`):** Saves header, line items, and validation status in one PostgreSQL transaction and returns JSON (`201`/`200`) to render `/pos/<id>/review`.

---

## 4. PDF Readability Detection (`assess_text_readability`)

Implemented in `services/pdf_parser.py` (`L107-143`) rather than a naive character-count check:
1. Requires `>= 25` non-whitespace characters (`< 25` classifies as scanned/empty image).
2. Flags garbled encodings (`sample_4_garbled.pdf`) when suspicious non-ASCII/control characters exceed **5%** of compact characters (`suspicious_ratio > 0.05`).
3. Requires `>= 5` alphabetic words, alphanumeric density `>= 45%`, and `>= 2` PO domain keywords (such as `purchase`, `vendor`, `total`, `sku`, `qty`, `amount`, `date`).

Handled messiness includes varied date formats (`DD-MM-YYYY`, `DD/MM/YYYY`, `DD.MM.YYYY`, `15 Nov 2026`), Indian/plain currency strings (`₹1,24,500.00`, `Rs. 124500`, `INR 1,24,500`), varied header labels (`PO Number`, `Purchase Order No.`, `Order Date`, `Grand Total`), `Sr.` columns, and multi-line wrapped item descriptions.

---

## 5. Authorization Rules, HTTP Decisions & Data Integrity

| Security / Integrity Control | HTTP | Exact Code Location |
|---|---|---|
| Session loading & deactivated user revocation | `401` | `load_current_user` (`services/authorization.py:L27-39`), `_authenticate_user` (`routes/auth.py:L39-50`) |
| Unauthenticated API access | `401` | `login_required_api` (`services/authorization.py:L42-51`) |
| Creator/Approver/Admin role guard | `403` | `require_creator_role` (`L66-69`), `require_approver_role` (`L72-75`), `require_admin_role` (`L78-81`) |
| Self-approval/rejection blocked (including `lead1`) | `403` | `get_authorized_po_for_decision` (`L171-175`), `WHERE creator_id != user.id` (`services/workflow.py:L234,L273`) |
| Approver attempting creator mutation | `403` | `get_authorized_po_for_creator_mutation` (`services/authorization.py:L140-143`) |
| Cross-creator PO/PDF access (IDOR defense) | `404` | `get_authorized_po_for_view` (`services/authorization.py:L105-126`) |
| Duplicate `po_number` / state lock / concurrent approval / non-DRAFT delete | `409` | `services/workflow.py` (`update_po_contents`, `submit_po`, `approve_po`, `reject_po`), `services/admin_service.py` (`soft_delete_draft_po:L430`), `routes/purchase_orders.py:L753-768` |
| Missing CSRF, blank reject reason, failed math/required checks | `400` | `services/validation.py:L250-380`, `services/workflow.py:L259-295`, `CSRFProtect` (`app.py`) |

- **401 vs 403 vs 404 Rationale:** Unauthenticated `/api/*` requests and inactive/pending logins return `401`. Authenticated users lacking the required role or attempting self-approval/approver-mutation on a visible record receive `403`. Accessing another creator's PO by ID returns **`404`** (`get_authorized_po_for_view`) rather than `403` so attackers cannot enumerate whether private PO IDs or drafts exist.
- **Uniqueness, Atomicity & Paise Math:** Normalized uppercase `po_number` (`normalize_po_number`) carries a DB `UNIQUE` constraint across all POs including soft-deleted drafts (`NULL` allowed for incomplete manual drafts). Approvals and edits use conditional SQL `UPDATE ... WHERE id = :id AND status = ...` checks (`rowcount == 1`) so concurrent clicks cannot double-approve or overwrite submitted POs. All money is stored as `BIGINT` integer paise (`1 INR = 100 paise`) computed with `Decimal` (`ROUND_HALF_UP`) within `±₹1.00` (`100` paise) tolerance; header-only POs display **`Line items not checked`**.

---

## 6. Tech Stack, Engineering Decisions & Libraries

- **Frontend:** Built from scratch (no external starter template) using **React 19**, **TypeScript**, **Vite 8**, **Tailwind CSS v4**, Radix UI primitives (shadcn/ui component pattern), `lucide-react`, and `sonner`, compiled into tracked `frontend/dist/` and served single-origin by Flask (`services/spa.py`) to avoid cross-origin cookie issues.
- **Backend:** **Python 3.12**, **Flask 3.1.2**, **Flask-WTF 1.3.0**, **SQLAlchemy 2.1.6**, **psycopg2-binary**, **bcrypt 5.0.0**, **PyMuPDF 1.28.2**, **httpx 0.28.1**, and **Gunicorn 27.0.1** (`--workers 1 --threads 4 --timeout 60` for Render 512 MB RAM).
- **CSRF Configuration (`config.py:L52`):** `WTF_CSRF_SSL_STRICT = False` lets HTTPS API clients (`curl`/`httpx`/Postman) submit valid `X-CSRFToken` headers without browser `Referer` restrictions while still rejecting missing/invalid tokens (`400`).

---

## 7. Local Setup & Test Results

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # Configure DATABASE_URL, SECRET_KEY, Supabase, and DEMO_*_PASSWORD
python -m database.seed         # Seeds 4 compulsory accounts + optional admin1
python -m pytest -v             # Runs local unit/integration suite
cd frontend && npm ci && npm run build && cd ..   # Optional: rebuild SPA bundle
gunicorn --bind 0.0.0.0:5000 "app:create_app()"
```

- **Local Automated Suite (`python -m pytest -v`):** **58 passed, 0 failed, 6 skipped** (the 6 live tests skip unless `LIVE_BASE_URL` is set). Note: `tests/test_ocr.py` tests NVIDIA CV OCR + text LLM stages using mocked `respx` HTTP responses.
- **Live Render E2E Suite (`LIVE_BASE_URL=https://pep-procurement-hub.onrender.com python -m pytest tests/test_live_e2e.py -v`):** **6 passed, 0 failed**—verifying `/health`, SPA bundle serving, sample 1–4 upload/duplicate/mismatch/garbled behavior, signed Supabase PDF downloads, RBAC/IDOR, concurrent approval locking, Playwright desktop/mobile UI (`creator1`, `approver1`, `/request-access`, `admin1`), onboarding, and `DRAFT` deletion.
- **CI:** `.github/workflows/ci.yml` executes `python -m pytest -v` and `frontend` `npm run build` (`tsc -b && vite build`) on pushes/PRs to `main`.

---

## 8. Known Limitations, Privacy & Next Steps

- **Free-Tier Limits:** Render free tier sleeps after inactivity (~30–60 s cold start) and caps RAM at 512 MB. Supabase free projects auto-pause after ~7 days without traffic—resume from the Supabase dashboard Project Overview before testing if `/health` returns `503`.
- **AI OCR Quotas & Privacy:** `NVIDIA_OCR_ENABLED` / `NVIDIA_API_KEY` are optional environment controls; free-tier keys enforce rate/credit caps (`429`/`402`), and `MAX_OCR_PAGES = 2` limits external latency under Gunicorn timeouts. Consented OCR transmits rendered PO page images and extracted text to NVIDIA endpoints (`ai.api.nvidia.com` / `integrate.api.nvidia.com`); future sensitive deployments can swap to a self-hosted OCR worker (e.g., PaddleOCR/Tesseract container).
- **Future Work:** Email/Slack status notifications, async background queue for multi-page (`>2`) scanned POs, and vendor master auto-matching.

---

## 9. AI Disclosure & Transcripts

- **AI Tools & Skills Used:** **ChatGPT** (initial planning & problem breakdown: https://chatgpt.com/share/6b0afb40-fd64-83e8-a834-7214d26409bd) and **Google Antigravity** (single continuous conversation `8d66e096-fd09-4250-955a-ab390429c50c` for full-stack implementation, debugging, deployment, and verification; built-in `antigravity-guide` docs reference consulted for transcript export support). No separate inline autocomplete tool was used independently.
- **Transcripts Directory:** See [`ai-session/README.md`](ai-session/README.md), [`ai-session/chatgpt-planning.md`](ai-session/chatgpt-planning.md) (58 prompts / 58 responses), and [`ai-session/antigravity-session.md`](ai-session/antigravity-session.md).
