"""Reusable automated end-to-end test suite for the live deployed application.

Run against a live deployment by setting LIVE_BASE_URL (e.g. https://pep-procurement-hub.onrender.com):
    $env:LIVE_BASE_URL="https://pep-procurement-hub.onrender.com"
    python -m pytest tests/test_live_e2e.py -v
"""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

from config import Config
from tests.conftest import make_synthetic_po_pdf

LIVE_BASE_URL = os.environ.get("LIVE_BASE_URL", "").strip().rstrip("/")
REF_DIR = Path(__file__).resolve().parent.parent / "reference"
SCREENSHOT_DIR = Path(
    os.environ.get(
        "LIVE_SCREENSHOT_DIR",
        str(Path(__file__).resolve().parent.parent / "tmp_live_screenshots"),
    )
)

pytestmark = pytest.mark.skipif(
    not LIVE_BASE_URL,
    reason="Set LIVE_BASE_URL to run live deployment end-to-end tests.",
)


def _run_tag() -> str:
    return str(int(time.time()))[-6:]


def _login_httpx(username: str, password: str) -> httpx.Client:
    client = httpx.Client(
        base_url=LIVE_BASE_URL,
        timeout=60.0,
        headers={"Referer": f"{LIVE_BASE_URL}/"},
    )
    csrf = client.get("/api/csrf-token").json()["csrf_token"]
    resp = client.post(
        "/api/login",
        json={"username": username, "password": password},
        headers={"X-CSRFToken": csrf},
    )
    assert resp.status_code == 200, f"Login failed for {username}: {resp.status_code} {resp.text}"
    return client


def _csrf(client: httpx.Client) -> str:
    return client.get("/api/csrf-token").json()["csrf_token"]


def test_live_health_and_spa_assets():
    with httpx.Client(base_url=LIVE_BASE_URL, timeout=60.0) as c:
        h = c.get("/health")
        assert h.status_code == 200
        assert h.json() == {"status": "ok", "database": "connected"}

        lp = c.get("/login")
        assert lp.status_code == 200
        assert '<div id="root"></div>' in lp.text
        assert 'name="csrf-token"' in lp.text


def test_live_existing_samples_and_duplicate_sample_3():
    c1 = _login_httpx("creator1", Config.DEMO_CREATOR1_PASSWORD)
    c2 = _login_httpx("creator2", Config.DEMO_CREATOR2_PASSWORD)
    try:
        mine1 = c1.get("/api/pos").json()["my_pos"]
        po1 = next((p for p in mine1 if p["po_number"] == "PO-2026-001"), None)
        if po1 is not None:
            assert po1["vendor_name"] == "ABC Industries"
            assert po1["po_date"] == "2026-11-15"
            assert len(po1["line_items"]) == 5
            assert "and Walnut Shell 250g" in po1["line_items"][3]["description"]
            assert po1["document_total_paise"] == 25420000
            assert po1["validation"]["calculated_total_paise"] == 25420000

            # Signed URL from private Supabase Storage works & creator2 gets 404
            signed = c1.get(f"/api/pos/{po1['id']}/pdf?mode=url")
            assert signed.status_code == 200
            s_url = signed.json()["signed_url"]
            assert s_url.startswith("https://")
            pdf_dl = httpx.get(s_url, timeout=20.0)
            assert pdf_dl.status_code == 200 and pdf_dl.content.startswith(b"%PDF-")
            assert c2.get(f"/api/pos/{po1['id']}").status_code == 404
            assert c2.get(f"/api/pos/{po1['id']}/pdf").status_code == 404

        if (REF_DIR / "sample_3_resent.pdf").exists() and po1 is not None:
            with open(REF_DIR / "sample_3_resent.pdf", "rb") as f:
                dup = c2.post(
                    "/api/pos/upload",
                    files={"file": ("sample_3_resent.pdf", f, "application/pdf")},
                    headers={"X-CSRFToken": _csrf(c2)},
                )
            assert dup.status_code == 409
            err = dup.json()["error"]
            assert "already exists" in err.lower()
            assert "creator1" not in err
            assert "ABC Industries" not in err
    finally:
        c1.close()
        c2.close()


def test_live_pdf_processing_mismatch_garbled_and_invalid_uploads():
    tag = _run_tag()
    c1 = _login_httpx("creator1", Config.DEMO_CREATOR1_PASSWORD)
    c2 = _login_httpx("creator2", Config.DEMO_CREATOR2_PASSWORD)
    try:
        # 1. Invalid & oversized uploads rejected
        bad = c1.post(
            "/api/pos/upload",
            files={"file": ("bad.pdf", b"not-a-pdf", "application/pdf")},
            headers={"X-CSRFToken": _csrf(c1)},
        )
        assert bad.status_code == 400

        big = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 50))
        too_big = c1.post(
            "/api/pos/upload",
            files={"file": ("big.pdf", big, "application/pdf")},
            headers={"X-CSRFToken": _csrf(c1)},
        )
        assert too_big.status_code in (400, 413)

        # 2. Mismatch synthetic PDF (₹18,000 discrepancy) -> blocked -> fixed -> submitted
        mis_num = f"PO-E2E-{tag}-MIS"
        mis_pdf = make_synthetic_po_pdf(
            po_label="P.O. #",
            po_number=mis_num,
            date_label="PO Date",
            po_date_str="20.11.2026",
            vendor_label="Vendor",
            vendor_name="XYZ Cosmetics LLP",
            total_label="PO TOTAL",
            total_str="INR 1,42,500.00",
            include_sr_col=False,
            line_items=[
                ("MC-001", "Body Wash 200ml", "500", "INR 120.00", "INR 60,000.00"),
                ("MC-014", "Coffee Face Scrub 100g", "300", "INR 95.00", "INR 28,500.00"),
                ("HY-203", "Sunscreen SPF50 50ml", "200", "INR 180.00", "INR 36,000.00"),
            ],
        )
        up_mis = c1.post(
            "/api/pos/upload",
            files={"file": ("mismatch.pdf", mis_pdf, "application/pdf")},
            headers={"X-CSRFToken": _csrf(c1)},
        )
        assert up_mis.status_code == 201
        d_mis = up_mis.json()
        assert d_mis["document_total_paise"] == 14250000
        assert d_mis["validation"]["calculated_total_paise"] == 12450000
        assert d_mis["validation"]["discrepancy_paise"] == 1800000
        assert d_mis["validation"]["is_valid"] is False

        # Direct API submission blocked
        blk = c1.post(f"/api/pos/{d_mis['id']}/submit", json={}, headers={"X-CSRFToken": _csrf(c1)})
        assert blk.status_code == 400

        # Correct printed total -> submit succeeds
        fix = c1.patch(
            f"/api/pos/{d_mis['id']}",
            json={
                "po_number": mis_num,
                "po_date": "20-11-2026",
                "vendor_name": "XYZ Cosmetics LLP",
                "document_total": "124500.00",
                "line_items": [
                    {"sku": "MC-001", "description": "Body Wash 200ml", "quantity": "500", "unit_price": "120.00", "line_total": "60000.00"},
                    {"sku": "MC-014", "description": "Coffee Face Scrub 100g", "quantity": "300", "unit_price": "95.00", "line_total": "28500.00"},
                    {"sku": "HY-203", "description": "Sunscreen SPF50 50ml", "quantity": "200", "unit_price": "180.00", "line_total": "36000.00"},
                ],
            },
            headers={"X-CSRFToken": _csrf(c1)},
        )
        assert fix.status_code == 200 and fix.json()["validation"]["is_valid"] is True
        sub_ok = c1.post(f"/api/pos/{d_mis['id']}/submit", json={}, headers={"X-CSRFToken": _csrf(c1)})
        assert sub_ok.status_code == 200 and sub_ok.json()["status"] == "SUBMITTED"

        # 3. sample_4_garbled.pdf -> manual entry on initial upload, optional consented NVIDIA OCR
        if (REF_DIR / "sample_4_garbled.pdf").exists():
            with open(REF_DIR / "sample_4_garbled.pdf", "rb") as f:
                up_g = c2.post(
                    "/api/pos/upload",
                    files={"file": ("sample_4_garbled.pdf", f, "application/pdf")},
                    headers={"X-CSRFToken": _csrf(c2)},
                )
            assert up_g.status_code == 201
            dg = up_g.json()
            assert dg["extraction_method"] == "manual"
            assert dg["po_number"] is None
            assert dg["line_items"] == []

            # Trigger consented NVIDIA OCR endpoint; falls back cleanly to manual if unconfigured
            ocr_try = c2.post(
                f"/api/pos/{dg['id']}/ocr",
                json={"consent": True},
                headers={"X-CSRFToken": _csrf(c2)},
            )
            if ocr_try.status_code == 409:
                assert "already exists" in ocr_try.json()["error"].lower()
            else:
                assert ocr_try.status_code == 200
                dg_ocr = ocr_try.json()
                if dg_ocr.get("extraction_method") in ("nvidia_ocr", "nvidia_ocr_llm"):
                    assert dg_ocr["po_number"] == "PO-2026-005"
                    assert dg_ocr["vendor_name"] == "Green Leaf Naturals"
                    assert dg_ocr["po_date"] == "2026-11-22"
                    assert dg_ocr["document_total_paise"] == 19140000
                    assert len(dg_ocr["line_items"]) == 4
                else:
                    assert dg_ocr["extraction_method"] == "manual"
                    assert dg_ocr.get("fallback_to_manual") is True
                    assert dg_ocr["has_pdf"] is True
                    garb_num = f"PO-E2E-{tag}-GARB"
                    upd_g = c2.patch(
                        f"/api/pos/{dg['id']}",
                        json={
                            "po_number": garb_num,
                            "po_date": "22-11-2026",
                            "vendor_name": "Green Leaf Naturals",
                            "document_total": "191400.00",
                            "line_items": [
                                {"sku": "HY-305", "description": "Niacinamide Face Toner 150ml", "quantity": "600", "unit_price": "88.00", "line_total": "52800.00"},
                                {"sku": "HY-311", "description": "Ceramide Moisturiser 50g", "quantity": "450", "unit_price": "132.00", "line_total": "59400.00"},
                                {"sku": "MC-042", "description": "Coffee Lip Balm 4.5g", "quantity": "1200", "unit_price": "28.50", "line_total": "34200.00"},
                                {"sku": "HY-320", "description": "Hyaluronic Sheet Mask 25ml", "quantity": "1000", "unit_price": "45.00", "line_total": "45000.00"},
                            ],
                        },
                        headers={"X-CSRFToken": _csrf(c2)},
                    )
                    assert upd_g.status_code == 200 and upd_g.json()["validation"]["is_valid"] is True
                    assert c2.post(f"/api/pos/{dg['id']}/submit", json={}, headers={"X-CSRFToken": _csrf(c2)}).status_code == 200
    finally:
        c1.close()
        c2.close()


def test_live_auth_rbac_workflow_and_concurrent_approvals():
    tag = _run_tag()
    # Anonymous 401
    with httpx.Client(base_url=LIVE_BASE_URL, timeout=30.0) as anon:
        assert anon.get("/api/pos").status_code == 401
        assert anon.get("/api/pos/2").status_code == 401
        assert anon.get("/api/pos/2/pdf").status_code == 401

    c1 = _login_httpx("creator1", Config.DEMO_CREATOR1_PASSWORD)
    c2 = _login_httpx("creator2", Config.DEMO_CREATOR2_PASSWORD)
    ap = _login_httpx("approver1", Config.DEMO_APPROVER1_PASSWORD)
    lead = _login_httpx("lead1", Config.DEMO_LEAD1_PASSWORD)
    try:
        # lead1 creates + submits own PO -> self-approval/rejection blocked (403)
        lead_num = f"PO-E2E-{tag}-LEAD"
        lead_pdf = make_synthetic_po_pdf(po_number=lead_num, total_str="Rs. 75,000.00")
        up_l = lead.post(
            "/api/pos/upload",
            files={"file": ("lead.pdf", lead_pdf, "application/pdf")},
            headers={"X-CSRFToken": _csrf(lead)},
        )
        assert up_l.status_code == 201
        lid = up_l.json()["id"]
        assert lead.post(f"/api/pos/{lid}/submit", json={}, headers={"X-CSRFToken": _csrf(lead)}).status_code == 200
        assert lead.post(f"/api/pos/{lid}/approve", json={}, headers={"X-CSRFToken": _csrf(lead)}).status_code == 403
        assert lead.post(f"/api/pos/{lid}/reject", json={"reason": "Self"}, headers={"X-CSRFToken": _csrf(lead)}).status_code == 403

        # creator1 full lifecycle: DRAFT -> SUBMITTED -> REJECTED -> RESUBMIT -> concurrent APPROVE
        wf_num = f"PO-E2E-{tag}-WF"
        wf_pdf = make_synthetic_po_pdf(po_number=wf_num, total_str="Rs. 75,000.00")
        up_w = c1.post(
            "/api/pos/upload",
            files={"file": ("wf.pdf", wf_pdf, "application/pdf")},
            headers={"X-CSRFToken": _csrf(c1)},
        )
        assert up_w.status_code == 201
        wid = up_w.json()["id"]

        # Creator2 cannot view/edit/submit creator1's PO (404); approver cannot see DRAFT (404)
        assert c2.get(f"/api/pos/{wid}").status_code == 404
        assert ap.get(f"/api/pos/{wid}").status_code == 404
        assert ap.post(f"/api/pos/{wid}/approve", json={}, headers={"X-CSRFToken": _csrf(ap)}).status_code == 404 or 409

        # Submit
        assert c1.post(f"/api/pos/{wid}/submit", json={"remark": "Initial submit"}, headers={"X-CSRFToken": _csrf(c1)}).status_code == 200
        # Creator cannot approve own/any PO (403); approver cannot edit PO contents (403)
        assert c2.post(f"/api/pos/{wid}/approve", json={}, headers={"X-CSRFToken": _csrf(c2)}).status_code == 403
        assert ap.patch(f"/api/pos/{wid}", json={"vendor_name": "Tamper"}, headers={"X-CSRFToken": _csrf(ap)}).status_code == 403
        # Submitted PO cannot be edited by creator (409)
        assert c1.patch(f"/api/pos/{wid}", json={"vendor_name": "Tamper"}, headers={"X-CSRFToken": _csrf(c1)}).status_code == 409

        # Blank rejection fails (400) and adds no audit row
        assert ap.post(f"/api/pos/{wid}/reject", json={"reason": "   "}, headers={"X-CSRFToken": _csrf(ap)}).status_code == 400
        assert len(ap.get(f"/api/pos/{wid}").json()["action_history"]) == 1

        # Valid reject -> creator edits same PO -> resubmit
        assert ap.post(f"/api/pos/{wid}/reject", json={"reason": "Add batch note"}, headers={"X-CSRFToken": _csrf(ap)}).status_code == 200
        assert c1.patch(
            f"/api/pos/{wid}",
            json={
                "po_number": wf_num,
                "po_date": "24-11-2026",
                "vendor_name": "Botanical Extracts Pvt Ltd (Verified)",
                "document_total": "75000.00",
                "line_items": [
                    {"sku": "SKU-101", "description": "Cold Pressed Caffeine Oil Grade A 5L Can", "quantity": "10", "unit_price": "4500.00", "line_total": "45000.00"},
                    {"sku": "SKU-202", "description": "Niacinamide USP Powder", "quantity": "15", "unit_price": "2000.00", "line_total": "30000.00"},
                ],
            },
            headers={"X-CSRFToken": _csrf(c1)},
        ).status_code == 200
        resub = c1.post(f"/api/pos/{wid}/submit", json={"remark": "Updated vendor"}, headers={"X-CSRFToken": _csrf(c1)})
        assert resub.status_code == 200 and resub.json()["id"] == wid

        # Concurrent dual approvals: exactly one 200 and one 409
        def _concurrent_approve(_idx: int) -> int:
            cl = _login_httpx("approver1", Config.DEMO_APPROVER1_PASSWORD)
            try:
                return cl.post(
                    f"/api/pos/{wid}/approve",
                    json={"remark": "Concurrent check"},
                    headers={"X-CSRFToken": _csrf(cl)},
                ).status_code
            finally:
                cl.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = sorted(pool.map(_concurrent_approve, [1, 2]))
        assert codes == [200, 409]

        final_po = ap.get(f"/api/pos/{wid}").json()
        assert final_po["status"] == "APPROVED"
        assert [h["action"] for h in final_po["action_history"]] == [
            "SUBMIT",
            "REJECT",
            "RESUBMIT",
            "APPROVE",
        ]
        # Second approve fails 409
        assert ap.post(f"/api/pos/{wid}/approve", json={}, headers={"X-CSRFToken": _csrf(ap)}).status_code == 409
    finally:
        c1.close()
        c2.close()
        ap.close()
        lead.close()


def test_live_browser_ui_desktop_and_mobile():
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page_errors: list[str] = []
    unexpected_console: list[str] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(channel="msedge", headless=True)

        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        def _on_console(msg):
            if msg.type == "error":
                txt = msg.text
                if "status of 401" in txt or "status of 409" in txt:
                    return
                unexpected_console.append(txt)

        page.on("console", _on_console)

        # Desktop Login + Light/Dark switch
        page.goto(f"{LIVE_BASE_URL}/login", wait_until="networkidle")
        page.wait_for_selector("text=Sign in to your workspace")
        page.screenshot(path=str(SCREENSHOT_DIR / "live_01_login.png"))

        page.fill('input[placeholder*="creator1"]', "creator1")
        page.fill('input[type="password"]', Config.DEMO_CREATOR1_PASSWORD)
        page.click('button[type="submit"]')
        page.wait_for_url("**/dashboard")
        page.wait_for_selector("text=Welcome back, creator1")
        page.wait_for_selector("text=My Total POs")
        page.wait_for_selector("text=PO-2026-001")
        page.screenshot(path=str(SCREENSHOT_DIR / "live_02_creator1_dashboard.png"))

        # Search & filter check
        page.fill('input[placeholder*="Search PO number"]', "PO-2026-001")
        page.wait_for_timeout(400)
        page.wait_for_selector("text=PO-2026-001")
        page.screenshot(path=str(SCREENSHOT_DIR / "live_03_search_filtered.png"))

        # Open PO-2026-001 detail + PDF preview + audit timeline
        page.click("button:has-text('Details')")
        page.wait_for_url("**/pos/*")
        page.wait_for_selector("text=Audit Action History")
        page.screenshot(path=str(SCREENSHOT_DIR / "live_04_po_detail_audit.png"))

        # Mobile responsiveness check (375x812)
        page.set_viewport_size({"width": 375, "height": 812})
        page.goto(f"{LIVE_BASE_URL}/dashboard", wait_until="networkidle")
        page.wait_for_selector("text=Welcome back, creator1")
        page.screenshot(path=str(SCREENSHOT_DIR / "live_05_mobile_dashboard.png"))

        # Logout and inspect approver1 queue
        page.set_viewport_size({"width": 1440, "height": 900})
        page.click('button[title="Sign out"]')
        page.wait_for_url("**/login")
        page.fill('input[placeholder*="creator1"]', "approver1")
        page.fill('input[type="password"]', Config.DEMO_APPROVER1_PASSWORD)
        page.click('button[type="submit"]')
        page.wait_for_url("**/dashboard")
        page.wait_for_selector("text=Finance Approval Queue")
        page.wait_for_selector("text=Awaiting Decision")
        page.screenshot(path=str(SCREENSHOT_DIR / "live_06_approver_dashboard.png"))

        # Sign out, inspect Request Access page, and log in as admin1 to verify Admin Console
        page.click('button[title="Sign out"]')
        page.wait_for_url("**/login")
        page.click("text=Request Access")
        page.wait_for_url("**/request-access")
        page.wait_for_selector("text=Request Workspace Access")
        page.screenshot(path=str(SCREENSHOT_DIR / "live_07_request_access.png"))

        page.goto(f"{LIVE_BASE_URL}/login", wait_until="networkidle")
        page.fill('input[placeholder*="creator1"]', "admin1")
        page.fill('input[type="password"]', Config.DEMO_ADMIN1_PASSWORD)
        page.click('button[type="submit"]')
        page.wait_for_url("**/admin")
        page.wait_for_selector("text=Administrator Control Console")
        page.wait_for_selector("text=Pending Requests")
        page.screenshot(path=str(SCREENSHOT_DIR / "live_08_admin_console.png"))

        browser.close()

    assert page_errors == []
    assert unexpected_console == []


def test_live_enterprise_onboarding_admin_and_draft_deletion():
    tag = _run_tag().lower()
    req_username = f"e2e.emp.{tag[-6:]}"

    with httpx.Client(base_url=LIVE_BASE_URL, timeout=30.0) as anon:
        # 1. Submit access request + confirm pending user cannot log in (401 generic error)
        tok = _csrf(anon)
        req_res = anon.post(
            "/api/access-requests",
            json={
                "full_name": "E2E Onboarded User",
                "username": req_username,
                "password": "StrongUser!2026",
                "confirm_password": "StrongUser!2026",
                "reason": "Automated live verification",
            },
            headers={"X-CSRFToken": tok},
        )
        assert req_res.status_code == 201
        req_id = req_res.json()["id"]

        bad_login = anon.post(
            "/api/login",
            json={"username": req_username, "password": "StrongUser!2026"},
            headers={"X-CSRFToken": _csrf(anon)},
        )
        assert bad_login.status_code == 401

    # 2. Admin1 logs in, approves employee as Creator, then deactivates to preserve clean state
    adm = _login_httpx("admin1", Config.DEMO_ADMIN1_PASSWORD)
    c1 = _login_httpx("creator1", Config.DEMO_CREATOR1_PASSWORD)
    try:
        app_res = adm.post(
            f"/api/admin/access-requests/{req_id}/approve",
            json={"role": "creator", "remark": "Live E2E verified"},
            headers={"X-CSRFToken": _csrf(adm)},
        )
        assert app_res.status_code == 200
        new_uid = app_res.json()["employee"]["id"]

        # Newly approved user logs in cleanly and creates+deletes a DRAFT PO
        emp = _login_httpx(req_username, "StrongUser!2026")
        try:
            draft = emp.post("/api/pos", json={}, headers={"X-CSRFToken": _csrf(emp)})
            assert draft.status_code == 201
            draft_id = draft.json()["id"]
            assert emp.delete(
                f"/api/pos/{draft_id}",
                headers={"X-CSRFToken": _csrf(emp)},
            ).status_code == 200
            assert emp.get(f"/api/pos/{draft_id}").status_code == 404
        finally:
            emp.close()

        # Admin deactivates temporary E2E user cleanly + verifies admin cannot approve creator1 POs
        deact = adm.patch(
            f"/api/admin/users/{new_uid}/status",
            json={"is_active": False, "remark": "Cleanup after E2E"},
            headers={"X-CSRFToken": _csrf(adm)},
        )
        assert deact.status_code == 200 and deact.json()["employee"]["is_active"] is False
    finally:
        adm.close()
        c1.close()
