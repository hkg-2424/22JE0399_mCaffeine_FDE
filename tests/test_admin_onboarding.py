"""Tests for Admin role governance, employee onboarding workflow, security, and audit integrity."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from models import AdminAuditHistory, EmployeeAccessRequest, User, db
from tests.conftest import (
    api_patch,
    api_post,
    api_upload,
    auth_client,
    get_csrf_token,
    login_api,
    make_synthetic_po_pdf,
)


def _submit_access_req(client, full_name: str, username: str, password: str = "StrongPass!2026", reason: str = "Procurement team"):
    token = get_csrf_token(client)
    return client.post(
        "/api/access-requests",
        json={
            "full_name": full_name,
            "username": username,
            "password": password,
            "confirm_password": password,
            "reason": reason,
        },
        headers={"X-CSRFToken": token},
    )


def test_access_request_validation_duplicate_generic_login_and_pending_blocked(app):
    anon = app.test_client()

    # Weak password / mismatched passwords rejected
    bad_pw = _submit_access_req(anon, "Riya Sharma", "riya.sharma", password="weak")
    assert bad_pw.status_code == 400

    # Privilege escalation via extra fields rejected with 403
    token = get_csrf_token(anon)
    esc = anon.post(
        "/api/access-requests",
        json={
            "full_name": "Evil User",
            "username": "evil.user",
            "password": "StrongPass!2026",
            "confirm_password": "StrongPass!2026",
            "is_admin": True,
        },
        headers={"X-CSRFToken": token},
    )
    assert esc.status_code == 403

    # Username already occupied by existing user (creator1) rejected cleanly
    dup_existing = _submit_access_req(anon, "Fake Creator", "  CREATOR1  ")
    assert dup_existing.status_code == 409

    # Valid submission succeeds with normalized lowercase username and bcrypt hash in DB
    ok = _submit_access_req(anon, "Riya Sharma", "  Riya.Sharma  ")
    assert ok.status_code == 201
    assert ok.get_json()["username"] == "riya.sharma"
    assert ok.get_json()["status"] == "PENDING"

    with app.app_context():
        req_row = db.session.execute(
            select(EmployeeAccessRequest).where(EmployeeAccessRequest.username == "riya.sharma")
        ).scalar_one()
        assert req_row.password_hash != "StrongPass!2026"
        assert req_row.password_hash.startswith("$2")

    # Duplicate pending access request blocked
    dup_pending = _submit_access_req(anon, "Riya Duplicate", "riya.sharma")
    assert dup_pending.status_code == 409

    # Pending user cannot log in AND login error is identical to unknown user (no enumeration)
    pending_login = login_api(anon, "riya.sharma", "StrongPass!2026")
    unknown_login = login_api(anon, "totally.unknown", "StrongPass!2026")
    assert pending_login.status_code == 401
    assert unknown_login.status_code == 401
    assert pending_login.get_json()["error"] == unknown_login.get_json()["error"]


def test_non_admin_blocked_from_admin_endpoints_and_admin_cannot_approve_pos(app):
    c1 = auth_client(app, "creator1")
    a1 = auth_client(app, "approver1")
    l1 = auth_client(app, "lead1")
    adm = auth_client(app, "admin1")

    for non_admin in (c1, a1, l1):
        assert non_admin.get("/api/admin/overview").status_code == 403
        assert api_post(non_admin, "/api/admin/access-requests/1/approve", {"role": "creator"}).status_code == 403
        assert api_patch(non_admin, "/api/admin/users/1/status", {"is_active": False}).status_code == 403

    # Upload + submit a PO as creator1
    up = api_upload(c1, "/api/pos/upload", make_synthetic_po_pdf(po_number="PO-2026-ADM-GUARD"), "adm.pdf")
    po_id = up.get_json()["id"]
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 200

    # admin1 cannot create, edit, submit, approve, reject, or delete POs (onboarding separated from finance!)
    assert api_post(adm, f"/api/pos/{po_id}/approve", {"remark": "Admin bypass"}).status_code == 403
    assert api_post(adm, f"/api/pos/{po_id}/reject", {"reason": "Admin bypass"}).status_code == 403
    assert api_upload(adm, "/api/pos/upload", make_synthetic_po_pdf(po_number="PO-ADM-NO"), "x.pdf").status_code == 403
    assert adm.get(f"/api/pos/{po_id}/pdf").status_code == 404


def test_admin_approve_reject_concurrent_and_username_conflict_and_audit(app):
    anon = app.test_client()
    r_ok = _submit_access_req(anon, "Arjun Mehta", "arjun.mehta")
    req_id = r_ok.get_json()["id"]

    r_rej = _submit_access_req(anon, "Spam Applicant", "spam.user")
    rej_id = r_rej.get_json()["id"]

    r_conflict = _submit_access_req(anon, "Conflict User", "conflict.user")
    conf_id = r_conflict.get_json()["id"]

    adm = auth_client(app, "admin1")
    overview = adm.get("/api/admin/overview")
    assert overview.status_code == 200
    ov_data = overview.get_json()
    assert ov_data["counts"]["pending_requests"] == 3
    assert "password_hash" not in str(ov_data)

    # Reject requires non-empty reason
    assert api_post(adm, f"/api/admin/access-requests/{rej_id}/reject", {"reason": "  "}).status_code == 400
    rej_res = api_post(adm, f"/api/admin/access-requests/{rej_id}/reject", {"reason": "Unverified employee ID"})
    assert rej_res.status_code == 200
    assert rej_res.get_json()["request"]["status"] == "REJECTED"
    assert login_api(anon, "spam.user", "StrongPass!2026").status_code == 401

    # Concurrent admin approval of the same request: exactly one 200, one 409!
    adm_a = auth_client(app, "admin1")
    adm_b = auth_client(app, "admin1")
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(
            pool.map(
                lambda cl: api_post(
                    cl,
                    f"/api/admin/access-requests/{req_id}/approve",
                    {"role": "lead", "remark": "Approved for procurement"},
                ).status_code,
                [adm_a, adm_b],
            )
        )
    assert codes == [200, 409]

    # Approved user can now log in with original credentials and owns Lead (Creator + Approver, NOT Admin)
    emp_client = app.test_client()
    emp_login = login_api(emp_client, "arjun.mehta", "StrongPass!2026")
    assert emp_login.status_code == 200
    emp_user = emp_login.get_json()["user"]
    assert emp_user["is_creator"] is True
    assert emp_user["is_approver"] is True
    assert emp_user["is_admin"] is False

    # Username conflict detected gracefully during approval if username became occupied in the meantime
    with app.app_context():
        db.session.add(
            User(
                username="conflict.user",
                full_name="Preexisting",
                password_hash="x",
                is_creator=True,
                is_approver=False,
            )
        )
        db.session.commit()

    conf_resp = api_post(adm, f"/api/admin/access-requests/{conf_id}/approve", {"role": "creator"})
    assert conf_resp.status_code == 409
    assert "already occupied" in conf_resp.get_json()["error"].lower()
    with app.app_context():
        # Must roll back cleanly back to PENDING without overwriting existing User
        assert db.session.get(EmployeeAccessRequest, conf_id).status == "PENDING"


def test_role_modification_protected_accounts_and_deactivated_session_invalidation(app):
    anon = app.test_client()
    req_id = _submit_access_req(anon, "Neha Verma", "neha.verma").get_json()["id"]
    adm = auth_client(app, "admin1")
    app_res = api_post(adm, f"/api/admin/access-requests/{req_id}/approve", {"role": "creator"})
    assert app_res.status_code == 200
    neha_id = app_res.get_json()["employee"]["id"]

    # Mandatory test accounts (creator1, creator2, approver1, lead1) are protected from deactivation & role stripping
    with app.app_context():
        creator1_id = db.session.execute(select(User.id).where(User.username == "creator1")).scalar_one()
        admin1_id = db.session.execute(select(User.id).where(User.username == "admin1")).scalar_one()

    assert api_patch(adm, f"/api/admin/users/{creator1_id}/status", {"is_active": False}).status_code == 403
    assert api_patch(
        adm,
        f"/api/admin/users/{creator1_id}/roles",
        {"is_creator": False, "is_approver": False, "is_admin": False},
    ).status_code == 403

    # Self-deactivation and last-admin demotion blocked
    assert api_patch(adm, f"/api/admin/users/{admin1_id}/status", {"is_active": False}).status_code == 400
    assert api_patch(
        adm,
        f"/api/admin/users/{admin1_id}/roles",
        {"is_creator": True, "is_approver": False, "is_admin": False},
    ).status_code == 400

    # Active session of Neha works while active, then is IMMEDIATELY invalidated upon deactivation!
    neha_client = app.test_client()
    assert login_api(neha_client, "neha.verma", "StrongPass!2026").status_code == 200
    assert neha_client.get("/api/me").status_code == 200

    deact = api_patch(
        adm,
        f"/api/admin/users/{neha_id}/status",
        {"is_active": False, "remark": "Left project"},
    )
    assert deact.status_code == 200
    assert deact.get_json()["employee"]["is_active"] is False

    # Existing cookie session is immediately rejected and login is refused
    assert neha_client.get("/api/me").status_code == 401
    assert neha_client.get("/api/pos").status_code == 401
    assert login_api(neha_client, "neha.verma", "StrongPass!2026").status_code == 401

    # Role update + reactivation works cleanly and records append-only audit history
    assert api_patch(
        adm,
        f"/api/admin/users/{neha_id}/roles",
        {"is_creator": True, "is_approver": True, "is_admin": False},
    ).status_code == 200
    assert api_patch(adm, f"/api/admin/users/{neha_id}/status", {"is_active": True}).status_code == 200
    relogin = login_api(neha_client, "neha.verma", "StrongPass!2026")
    assert relogin.status_code == 200
    assert relogin.get_json()["user"]["is_approver"] is True

    with app.app_context():
        actions = [
            row.action
            for row in db.session.execute(
                select(AdminAuditHistory).order_by(AdminAuditHistory.id)
            ).scalars().all()
        ]
        assert "ACCESS_REQUEST_APPROVED" in actions
        assert "USER_DEACTIVATED" in actions
        assert "USER_ROLE_UPDATED" in actions
        assert "USER_ACTIVATED" in actions
