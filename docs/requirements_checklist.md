# Requirements Traceability Checklist — PEP Procurement Hub

Source of truth: [PEP Brands FDE Technical Assignment.pdf](../reference/PEP%20Brands%20FDE%20Technical%20Assignment.pdf)

| ID | Category | Requirement | Implemented Location | Status |
|---|---|---|---|---|
| CA-01 | Core A (25) | Username/email + password login with bcrypt hashing | `routes/auth.py`, `database/seed.py`, `models.py` | Done & Tested |
| CA-02 | Core A (25) | Four seeded demo accounts: `creator1`, `creator2`, `approver1`, `lead1` | `database/seed.py` (idempotent CLI + startup seed) | Done & Tested |
| CA-03 | Core A (25) | Unauthenticated protected API request returns HTTP 401 | `services/authorization.py` (`login_required_api`) | Done & Tested |
| CA-04 | Core A (25) | Only Approvers can approve/reject (403 for Creators) | `services/authorization.py`, `routes/approvals.py` | Done & Tested |
| CA-05 | Core A (25) | Self-approval/rejection blocked for all users including `lead1` (403) | `services/authorization.py`, `services/workflow.py` | Done & Tested |
| CA-06 | Core A (25) | Creators list, open, edit, submit only own POs; other's PO returns 404 | `services/authorization.py`, `routes/purchase_orders.py` | Done & Tested |
| CA-07 | Core A (25) | Approvers see SUBMITTED POs (and their own decided POs read-only); cannot edit contents (403) | `services/authorization.py`, `routes/purchase_orders.py` | Done & Tested |
| CA-08 | Core A (25) | State machine: `DRAFT->SUBMITTED->APPROVED`, `SUBMITTED->REJECTED->SUBMITTED`; invalid transition returns 409 | `services/workflow.py` (conditional SQL update) | Done & Tested |
| CA-09 | Core A (25) | Rejection requires non-empty reason (400 if blank) | `services/workflow.py`, `routes/approvals.py` | Done & Tested |
| CA-10 | Core A (25) | Creator edits allowed only in `DRAFT` or `REJECTED`; `SUBMITTED`/`APPROVED` locked | `services/workflow.py`, `routes/purchase_orders.py` | Done & Tested |
| CA-11 | Core A (25) | Append-only action history (`SUBMIT`, `APPROVE`, `REJECT`, `RESUBMIT`) in same DB transaction | `models.py` (`POActionHistory`), `services/workflow.py` | Done & Tested |
| CA-12 | Core A (25) | CSRF protection, secure sessions, no mass assignment | `app.py` (`CSRFProtect`), `config.py`, `routes/purchase_orders.py` | Done & Tested |
| CB-01 | Core B (20) | Public deployment on free host (Render) + hosted PostgreSQL (Supabase) | `render.yaml`, `config.py` | Code Ready (Needs Cloud Setup) |
| CB-02 | Core B (20) | DB-level unique constraint on normalized PO number; money in integer paise; ISO dates stored, DD-MM-YYYY displayed | `models.py`, `database/schema.sql`, `services/validation.py` | Done & Tested |
| CB-03 | Core B (20) | Private object storage (Supabase Storage) with short-lived signed URLs; no local permanent files | `services/storage.py` | Done & Unit-Tested (Needs Live Bucket Check) |
| CB-04 | Core B (20) | `/health` executes real DB query (`200` if reachable, `503` if unreachable; no secrets/stack traces) | `routes/health.py` | Done & Tested |
| CB-05 | Core B (20) | Centralized error handling + timestamped request-ID logs; no secret leaks | `app.py`, `templates/errors/` | Done & Tested |
| CB-06 | Core B (20) | Secrets in env vars only + `.env.example` + clean `.gitignore` | `.env.example`, `.gitignore`, `config.py` | Done & Verified |
| P1-L1 | Part 1 L1 (8) | Upload 1 PDF (<= 5 MB), validate PDF, extract PO number, date, vendor, printed total; editable review form; extraction method saved | `routes/purchase_orders.py`, `services/pdf_parser.py` | Done & Tested |
| P1-L2 | Part 1 L2 (7) | Extract all line items (SKU, description incl. wrapped lines, qty, unit price, line total) into editable table | `services/pdf_parser.py`, `templates/po_review.html` | Done & Tested |
| P1-V1 | Part 1 Validation | Server-side checks on review & submit: required fields, positive numbers, currency parsing, line maths (+/- Rs 1), PO maths (+/- Rs 1), "Line items not checked" when 0 rows | `services/validation.py` | Done & Tested |
| P1-V2 | Part 1 Duplicate | Normalized PO number uniqueness across all creators/statuses without leaking owner/details | `models.py`, `services/validation.py`, `IntegrityError` catch | Done & Tested |
| P1-G1 | Part 1 Unreadable | Garbled/scanned PDF detection (`sample_4_garbled.pdf`) -> clear message + blank manual form + retain PDF | `services/pdf_parser.py`, `templates/po_review.html` | Done & Tested |
| S-01 | Samples | Verify `sample_1_digital.pdf`, `sample_2_mismatch.pdf`, `sample_3_resent.pdf`, `sample_4_garbled.pdf` + synthetic PDFs | `tests/test_pdf_parser.py` | Done & Tested |
| D-01 | Docs (5+5) | ~2-page `README.md` with candidate info, logins, architecture diagram, request journey, 401/403/404, OCR section, limitations | `README.md` | Done (Update Live URL after Render deploy) |
| D-02 | Docs | Supporting docs (`deployment_guide.md`, `testing_report.md`, `interview_guide.md`) + unedited AI transcript in `ai-session/` | `docs/`, `ai-session/` | Done (Export chat at submission) |
| T-01 | Testing | Automated `pytest` suite covering all 30 security, workflow, validation, parser, health, and concurrency cases | `tests/` | Done & Tested |
