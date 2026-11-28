# Technical Interview Guide — PEP Procurement Hub

This guide maps every core architectural, security, parsing, and operational concept directly to the actual files and functions in this codebase.

---

## 1. Authentication vs. Authorization
- **Authentication ("Who are you?")**: Handled in [`routes/auth.py`](../routes/auth.py) (`_authenticate_user`, `/login`, `/api/login`). Looks up `User` by normalized `username` or `email` and verifies password with `bcrypt.checkpw` via [`database/seed.py`](../database/seed.py) (`verify_password`). Stores only `user_id` inside Flask's HMAC-signed cookie session (`SESSION_COOKIE_HTTPONLY=True`, `SameSite=Lax`, `Secure=True` in production).
- **Authorization ("What are you allowed to do?")**: Handled strictly on the server in [`services/authorization.py`](../services/authorization.py). Every request loads `g.current_user` from the database in `@app.before_request` ([`app.py`](../app.py)). We never trust client-supplied `user_id`, `creator_id`, `role`, or `status`.

## 2. CSRF, Mass Assignment & IDOR Protection
- **CSRF**: `CSRFProtect(app)` in [`app.py`](../app.py) protects all state-changing `POST`/`PATCH`/`PUT`/`DELETE` routes (both HTML forms via `{{ csrf_token() }}` and JSON APIs via `X-CSRFToken`).
- **Mass Assignment**: `api_update_po` and `save_po_page` in [`routes/purchase_orders.py`](../routes/purchase_orders.py) explicitly pass only `po_number`, `po_date`, `vendor_name`, `document_total`, and `line_items` to `update_po_contents`. Sensitive fields (`id`, `creator_id`, `status`, `extraction_method`, `original_pdf_storage_path`) are ignored if sent by a client.
- **IDOR & 404 vs. 403**: In `get_authorized_po_for_view` ([`services/authorization.py`](../services/authorization.py)), if `creator1` requests `creator2`'s PO ID (detail, edit, submit, or `/pdf`), the server returns **HTTP 404** instead of **403** so an attacker cannot enumerate valid PO IDs belonging to other creators.

## 3. Self-Approval Prevention & Dual-Role Users
- `lead1` has `is_creator=True` and `is_approver=True`.
- `get_authorized_po_for_decision` ([`services/authorization.py`](../services/authorization.py)) enforces:
  1. `require_approver_role(user)` -> `403` for Creators.
  2. `if po.creator_id == user.id: raise AuthorizationError(..., 403)` -> blocks `lead1` from approving/rejecting their own POs even via direct `curl`/`POST /api/pos/<id>/approve`.
  3. `if po.status != "SUBMITTED": raise AuthorizationError(..., 409)` -> prevents approving `DRAFT` or re-approving `APPROVED` POs.
- As defense-in-depth, `approve_po` and `reject_po` in [`services/workflow.py`](../services/workflow.py) also include `PurchaseOrder.creator_id != user.id` in the SQL `WHERE` clause!

## 4. State Machine, Concurrency & Append-Only Audit History
- Valid transitions: `DRAFT -> SUBMITTED`, `SUBMITTED -> APPROVED` (final), `SUBMITTED -> REJECTED` (reason required), `REJECTED -> SUBMITTED` (`RESUBMIT` on the **same** PO row).
- **Concurrency safety** ([`services/workflow.py`](../services/workflow.py)):
  - `approve_po` and `reject_po` execute an atomic conditional update:
    `UPDATE purchase_orders SET status = :new_status, updated_at = :now WHERE id = :id AND status = 'SUBMITTED' AND creator_id != :user_id`
  - If two Finance Managers (or a double-click) hit Approve concurrently, PostgreSQL's row lock guarantees only one `UPDATE` matches `rowcount == 1`. The second transaction gets `rowcount == 0`, rolls back, and returns **HTTP 409**.
  - `update_po_contents` similarly guards edits with `WHERE id = :id AND creator_id = :uid AND status IN ('DRAFT', 'REJECTED')`, so a late edit cannot overwrite a concurrently submitted PO.
  - The status `UPDATE` and `POActionHistory` `INSERT` commit in the **same SQLAlchemy transaction** — if either fails, both roll back.
  - Audit history has no update or delete routes in the API or UI.

## 5. Money Precision & Unique Constraints
- **Why no floats?** IEEE-754 binary floats cannot represent `0.1` or `₹245.50` accurately across sums, causing silent penny drift (e.g. `0.1 + 0.2 = 0.30000000000000004`). We store all monetary values as `BIGINT` integer paise (`1 INR = 100 paise`) and parse inputs using Python `Decimal` with `ROUND_HALF_UP` in [`services/validation.py`](../services/validation.py).
- **Global duplicate prevention**: `purchase_orders.po_number` has a database-level `UNIQUE` constraint (`models.py` / `database/schema.sql`). Before saving, `normalize_po_number` strips whitespace and uppercases (`"  po-2026-001 "` -> `"PO-2026-001"`). Empty strings map to `NULL` so multiple incomplete manual drafts can coexist while non-empty PO numbers are globally unique across all creators and statuses. Concurrent duplicate uploads trigger PostgreSQL `IntegrityError`, which rolls back, cleans up the uploaded PDF from object storage, and returns `409` without exposing the existing PO's owner or contents.

## 6. Digital vs. Scanned/Garbled PDFs & Coordinate Parsing
- **Garbled text detection** (`assess_text_readability` in [`services/pdf_parser.py`](../services/pdf_parser.py)):
  - Checks minimum non-whitespace character count (>= 25), suspicious non-ASCII / Latin-1 glyph ratio (`> 5%` flags `sample_4_garbled.pdf` where custom font encoding maps glyphs to `×¸÷¿«°¦¶...`), alphanumeric ratio (`>= 45%`), and PO domain keyword hits (`>= 2`).
  - When unreadable, returns `extraction_method="manual"` and leaves header/line items blank with a clear notice while retaining the original PDF in storage.
- **Coordinate-aware layout parsing**:
  - Uses `pymupdf`'s `page.get_text("words")` to cluster words into visual rows by y-midpoint (`y_tolerance=4.5pt`).
  - Header extraction supports both same-row `Label : Value` (`sample_1`, `sample_2`, `sample_3`) and boxed-grid `Label\nValue` layouts.
  - Table extraction dynamically detects header column x-bounds (`Sr.`, `SKU`/`Item Code`, `Description`, `Qty`, `Unit Price`/`Rate`, `Amount`) and assigns row words to columns by x-center. Rows that contain only `Description` text (no SKU/numbers) within `24pt` below the previous item merge into that item's description (capturing `MC-027`: `Coffee Body Scrub with Arabica Extract and Walnut Shell 250g`).
- **OCR failure modes & validation**: If OCR (e.g. Tesseract/PaddleOCR) were added for `sample_4_garbled.pdf`, common OCR errors include `0`/`O`, `1`/`l`/`I`, missed decimal points (`120.00` -> `12000`), or dropped commas. Our server-side financial validator (`qty * unit_price == line_total` and `sum(lines) == document_total` within `₹1.00`) would immediately catch and flag those OCR misreads before submission!

## 7. Object Storage, Signed URLs, Health & Production Triage
- **Object Storage vs. Render Disk**: Render's free-tier filesystem is ephemeral and wiped on every deploy/sleep restart. Original PDFs go to a private Supabase Storage bucket (`purchase-orders`) via [`services/storage.py`](../services/storage.py) using randomized UUID paths (`po-pdfs/YYYY/MM/<uuid>.pdf`). `SUPABASE_SERVICE_ROLE_KEY` stays strictly server-side; authorized users access PDFs after server-side permission checks via short-lived signed URLs (`expiresIn=300`).
- **Production Incident Triage Scenario**:
  > *"On Monday morning, the Finance Manager says the Approve button is failing and 12 POs need clearing by noon."*
  1. **Check Browser Network / DevTools**: What HTTP status code is `POST /pos/<id>/approve` or `/api/pos/<id>/approve` returning?
     - `401`: Session expired or `SESSION_COOKIE_SECURE=true` misconfigured over HTTP / `SECRET_KEY` rotated across workers.
     - `403`: Logged in as `lead1` trying to approve their own PO, or user lacks `is_approver=True`.
     - `409`: POs were already approved/rejected or still in `DRAFT`.
     - `400`: CSRF token expired/missing (`ProxyFix` / `SECRET_KEY` mismatch across Gunicorn workers if `SECRET_KEY` was randomly generated per worker!).
     - `500` / `503` / timeout: Backend or database failure.
  2. **Hit `/health`**:
     - `503 {"status": "error", "database": "unreachable"}` -> Check Supabase dashboard: did the free-tier DB auto-pause after 7 days of inactivity, or did `DATABASE_URL` / pooler credentials change?
     - `200 {"status": "ok"}` -> DB is reachable; inspect Render logs.
  3. **Inspect Render Logs by Request ID** (`X-Request-ID` header shown on error page / network tab):
     - Search `[req=<id>]` in Render log stream (format configured in `app.py`: `timestampZ LEVEL [req=...]`). Look for SQLAlchemy `OperationalError`, `IntegrityError`, or `AuthorizationError` warnings.
  4. **Check Recent Config / Deploys**:
     - Verify `SECRET_KEY` is static (not `os.urandom` per process, which breaks sessions & CSRF across `--workers 2`!), `DATABASE_URL` points to Supabase session pooler, and `ProxyFix` is enabled.

## 8. Potential Live Code Modification Exercises
- **Change tolerance from ₹1 to ₹5**: Edit `TOLERANCE_PAISE = 500` in [`services/validation.py`](../services/validation.py).
- **Add a new header label variant (e.g. `Indent No.`)**: Extend `po_num_label_re` in `_extract_header_fields` in [`services/pdf_parser.py`](../services/pdf_parser.py).
- **Allow dual-role `lead1` to approve only POs > ₹50,000, or require approval remarks above ₹1,00,000**: Add a check in `approve_po` inside [`services/workflow.py`](../services/workflow.py) using `po.document_total_paise > 10000000`.
- **Switch cross-creator access from `404` to `403`**: Change status code in `get_authorized_po_for_view` in [`services/authorization.py`](../services/authorization.py).
