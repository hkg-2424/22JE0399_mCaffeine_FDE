# Testing Report — PEP Procurement Hub

## Test Environment
- **Framework:** `pytest 9.2.0` on Python `3.12.10`
- **Local Isolation:** Each test runs against an isolated temporary SQLite database and temporary `local_storage` directory (`tests/conftest.py`), using genuine Flask test client HTTP sessions and CSRF validation.
- **Mocked Cloud Storage:** `tests/test_storage.py` verifies Supabase Storage REST upload, signed URL generation, and failure cleanup using a mocked `httpx.Client`.
- **Unverified Locally (Pending Live Deployment):** Hosted Supabase PostgreSQL concurrency/unique-constraint verification, live Supabase Storage bucket upload/signed URL download, and live Render `/health` + browser smoke verification.

## Test Coverage Matrix (28 Tests)

| File | Cases Covered | Status |
|---|---|---|
| `tests/test_auth.py` (6) | Invalid credentials (401), username & email login, anonymous API rejection (401), CSRF enforcement (400), logout session invalidation, production `SECRET_KEY` guard | Verified locally |
| `tests/test_permissions.py` (4) | Cross-creator isolation (404 on view/edit/submit/PDF), creator approve/reject block (403), `lead1` self-approval/rejection block (403), approver read-only enforcement & private draft hiding (404/403) | Verified locally |
| `tests/test_workflow.py` (4) | Invalid transitions (409 on draft approve, double approve, locked edit), blank rejection reason (400), reject-fix-resubmit same PO ID, 1-to-1 append-only audit history, failed actions create 0 audit rows, concurrent dual approvals (200 + 409), `/health` 200 & 503 on DB outage | Verified locally |
| `tests/test_validation.py` (6) | `₹`/`Rs.`/`INR` & Indian comma parsing, `DD-MM-YYYY`/`/`/`. `/`DD Mon YYYY` date parsing, global duplicate detection across creators without leaking owner, negative/non-finite inputs, line-math mismatch, ₹1.00 tolerance pass vs ₹1.01 fail, `"Line items not checked"` on header-only PO | Verified locally |
| `tests/test_pdf_parser.py` (3) | Non-PDF & >5 MB upload rejection, synthetic boxed-grid + `Sr.` + wrapped description extraction, all 4 assignment reference PDFs (`sample_1_digital.pdf`, `sample_2_mismatch.pdf`, `sample_3_resent.pdf`, `sample_4_garbled.pdf`) | Verified locally |
| `tests/test_browser_flows.py` (2) | End-to-end HTML form login -> PDF upload -> review submit -> approver reject flow, concurrent edit vs submit locking | Verified locally |
| `tests/test_storage.py` (3) | Supabase Storage upload/signed-URL/delete REST behavior (mocked `httpx`), Flask `Config` dict reading, and missing-credentials `StorageError` | Verified locally |
