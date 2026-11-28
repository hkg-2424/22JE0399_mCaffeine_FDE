"""Tests for assignment-compliant DRAFT PO soft-deletion & strict lifecycle protections."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from models import AdminAuditHistory, PurchaseOrder, db
from services.storage import StorageService
from tests.conftest import (
    api_delete,
    api_patch,
    api_post,
    api_upload,
    auth_client,
    make_synthetic_po_pdf,
)


def test_creator_can_soft_delete_own_draft_preserving_uniqueness_and_audit(app):
    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")

    pdf_bytes = make_synthetic_po_pdf(po_number="PO-2026-DEL-1")
    up = api_upload(c1, "/api/pos/upload", pdf_bytes, "draft.pdf")
    assert up.status_code == 201
    po_id = up.get_json()["id"]
    assert up.get_json()["permissions"]["can_delete"] is True

    # Delete own DRAFT with reason
    del_resp = api_delete(c1, f"/api/pos/{po_id}", {"reason": "Uploaded duplicate vendor draft"})
    assert del_resp.status_code == 200
    assert del_resp.get_json()["is_deleted"] is True

    # Excluded from creator dashboard and detail view returns 404
    dash = c1.get("/api/pos").get_json()
    assert all(p["id"] != po_id for p in dash["my_pos"])
    assert c1.get(f"/api/pos/{po_id}").status_code == 404

    # DB record, PDF file, and PO-number uniqueness + audit history are preserved!
    with app.app_context():
        row = db.session.get(PurchaseOrder, po_id)
        assert row is not None and row.is_deleted is True and row.po_number == "PO-2026-DEL-1"
        assert row.original_pdf_storage_path is not None
        assert len(StorageService(app.config).download_pdf_bytes(row.original_pdf_storage_path)) > 0
        audit = db.session.execute(
            select(AdminAuditHistory).where(
                AdminAuditHistory.target_po_id == po_id,
                AdminAuditHistory.action == "PO_DRAFT_DELETED",
            )
        ).scalar_one_or_none()
        assert audit is not None
        assert audit.remark == "Uploaded duplicate vendor draft"

    # Global PO-number uniqueness must still reject reusing PO-2026-DEL-1 even after soft delete
    dup = api_upload(c2, "/api/pos/upload", pdf_bytes, "reused.pdf")
    assert dup.status_code == 409


def test_unauthorized_deletions_rejected(app):
    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")
    a1 = auth_client(app, "approver1")
    adm = auth_client(app, "admin1")

    up = api_upload(c1, "/api/pos/upload", make_synthetic_po_pdf(po_number="PO-2026-DEL-2"), "p.pdf")
    po_id = up.get_json()["id"]

    # Another creator, approver, and admin1 cannot delete creator1's DRAFT PO
    assert api_delete(c2, f"/api/pos/{po_id}").status_code == 404
    assert api_delete(a1, f"/api/pos/{po_id}").status_code == 404
    assert api_delete(adm, f"/api/pos/{po_id}").status_code == 403

    # Submit the PO -> approver & admin1 still cannot delete it (and cannot approve/override)
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 200
    assert api_delete(a1, f"/api/pos/{po_id}").status_code == 403
    assert api_delete(adm, f"/api/pos/{po_id}").status_code == 403


def test_submitted_rejected_and_approved_pos_cannot_be_deleted_or_withdrawn(app):
    c1 = auth_client(app, "creator1")
    a1 = auth_client(app, "approver1")

    # Submitted PO -> direct delete AND withdraw both blocked with 409; APPROVED permanently locked
    r_sub = api_upload(c1, "/api/pos/upload", make_synthetic_po_pdf(po_number="PO-2026-LOCK-1"), "s.pdf")
    sid = r_sub.get_json()["id"]
    assert api_post(c1, f"/api/pos/{sid}/submit").status_code == 200
    po_sub = c1.get(f"/api/pos/{sid}").get_json()
    assert po_sub["permissions"]["can_delete"] is False

    assert api_delete(c1, f"/api/pos/{sid}").status_code == 409
    assert api_post(c1, f"/api/pos/{sid}/withdraw").status_code == 409

    # Approve -> still permanently locked
    assert api_post(a1, f"/api/pos/{sid}/approve", {"remark": "Approved"}).status_code == 200
    assert api_delete(c1, f"/api/pos/{sid}").status_code == 409
    assert api_post(c1, f"/api/pos/{sid}/withdraw").status_code == 409
    assert api_patch(c1, f"/api/pos/{sid}", {"vendor_name": "Tampered", "line_items": []}).status_code == 409

    # Rejected PO -> deletion is blocked (must preserve same record for fix & resubmit)
    r_rej = api_upload(c1, "/api/pos/upload", make_synthetic_po_pdf(po_number="PO-2026-REJ-1"), "r.pdf")
    rid = r_rej.get_json()["id"]
    assert api_post(c1, f"/api/pos/{rid}/submit").status_code == 200
    assert api_post(a1, f"/api/pos/{rid}/reject", {"reason": "Check line description"}).status_code == 200
    po_rej = c1.get(f"/api/pos/{rid}").get_json()
    assert po_rej["permissions"]["can_delete"] is False
    assert api_delete(c1, f"/api/pos/{rid}").status_code == 409
    assert c1.get(f"/api/pos/{rid}").status_code == 200


def test_concurrent_submit_and_delete_draft_cannot_conflict(app):
    c1_up = auth_client(app, "creator1")
    up = api_upload(c1_up, "/api/pos/upload", make_synthetic_po_pdf(po_number="PO-2026-RACE-1"), "race.pdf")
    po_id = up.get_json()["id"]

    c_del = auth_client(app, "creator1")
    c_sub = auth_client(app, "creator1")

    def _do_delete():
        return api_delete(c_del, f"/api/pos/{po_id}", {"reason": "Cancel draft"}).status_code

    def _do_submit():
        return api_post(c_sub, f"/api/pos/{po_id}/submit", {"remark": "Submit now"}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_del = pool.submit(_do_delete)
        f_sub = pool.submit(_do_submit)
        code_del = f_del.result()
        code_sub = f_sub.result()

    # Exactly one succeeds (200) and the other sees conflict/not-found (404 or 409)
    assert sorted([code_del, code_sub])[0] == 200
    assert sorted([code_del, code_sub])[1] in (404, 409)
