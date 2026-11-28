# Implementation Plan — PEP Procurement Hub

## Stack & Architectural Choices
- **Backend**: Python 3.12 + Flask 3.1 + Gunicorn (WSGI) on Render free tier.
- **Persistence**: SQLAlchemy 2.x + `psycopg2-binary` connecting to hosted Supabase PostgreSQL (`sqlite` used only in fast local unit tests; PostgreSQL-specific concurrency/uniqueness also verified against Supabase PostgreSQL).
- **Object Storage**: Supabase Storage private bucket (`purchase-orders`) accessed over HTTPS REST via `httpx` with `SUPABASE_SERVICE_ROLE_KEY` and short-lived signed URLs (with a local temp-directory backend solely for offline unit tests).
- **Security**: `bcrypt` password hashing, signed `HttpOnly`/`SameSite=Lax` Flask session cookies, `Flask-WTF` `CSRFProtect` across forms and API mutations, strict server-side authorization (`services/authorization.py`), and `404` on cross-creator PO access to prevent IDOR enumeration.
- **Money & Dates**: All monetary amounts stored as `BIGINT` integer paise (`1 INR = 100 paise`); calculations performed with `Decimal` and integer paise (`ROUND_HALF_UP`). Dates stored as SQL `DATE` (`YYYY-MM-DD`) and rendered in templates as `DD-MM-YYYY`.
- **PDF Parsing**: Coordinate-aware deterministic extraction with PyMuPDF (`pymupdf`) using word bounding boxes (`get_text("words")`), dynamic table column detection, wrapped description merging, multi-format date/currency parsing, and garbled text-layer quality heuristics.

## Differences Between Official Assignment PDF & Prompt Notes
1. **403 vs 404 on cross-creator PO access**: Official brief permits `403` or `404`; we enforce **`404`** to avoid leaking existence of other creators' POs, and document this in `README.md`.
2. **Duplicate approval status code**: Official brief permits `409` or `400`; we enforce **`409 Conflict`** for all invalid state transitions.
3. **Approver read access to decided POs**: Official brief highlights `SUBMITTED` POs for Approvers; we allow Approvers to also view (read-only) POs they personally approved/rejected so their audit queue remains traceable, while never exposing other creators' `DRAFT`s.
4. **Header-only POs**: Level 1 allows submitting a PO with 0 line items if header fields are complete, explicitly flagging `"Line items not checked"` rather than claiming financial validation passed.

## Phased Execution
1. **Phase 1 — Foundation & Early Deployment Readiness**: `config.py`, `models.py`, `database/schema.sql`, `routes/health.py`, `app.py` with structured logging, friendly error pages, `render.yaml`, initial commit.
2. **Phase 2 — Core A (Auth, Authorization, State Machine, Audit History)**: `database/seed.py`, `services/authorization.py`, `services/workflow.py`, `routes/auth.py`, `routes/approvals.py`, basic PO routes + login/dashboard/detail templates, Core A tests.
3. **Phase 3 & 4 — Private Storage, PDF L1 & L2 Parser, Financial Validation & UI**: `services/storage.py`, `services/pdf_parser.py`, `services/validation.py`, full `routes/purchase_orders.py`, polished Bootstrap UI (`dashboard.html`, `po_review.html`, `po_detail.html`), side-by-side PDF viewer.
4. **Phase 5 — Comprehensive Testing, Docs & Live Verification**: Full 30+ `pytest` suite (including synthetic PDFs and sample PDFs 1–4), `README.md`, `docs/deployment_guide.md`, `docs/testing_report.md`, `docs/interview_guide.md`, `ai-session/` instructions, live Render + Supabase verification.
