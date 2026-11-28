"""Server-side authorization, IDOR isolation, and self-approval tests."""

from __future__ import annotations

from tests.conftest import api_patch, api_post, api_upload, auth_client, make_synthetic_po_pdf


def _create_draft_via_api(client, po_number: str = "PO-2026-101") -> int:
    resp = api_post(
        client,
        "/api/pos",
        {
            "po_number": po_number,
            "po_date": "15-11-2026",
            "vendor_name": "ABC Industries",
            "document_total": "1000.00",
            "line_items": [
                {
                    "sku": "MC-001",
                    "description": "Body Wash",
                    "quantity": "10",
                    "unit_price": "100.00",
                    "line_total": "1000.00",
                }
            ],
        },
    )
    assert resp.status_code == 201
    return resp.get_json()["id"]


def test_creator1_cannot_view_edit_submit_or_download_creator2_po(app):
    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")

    pdf_bytes = make_synthetic_po_pdf(po_number="PO-2026-202")
    up = api_upload(c2, "/api/pos/upload", pdf_bytes, "c2.pdf")
    assert up.status_code == 201
    po_id = up.get_json()["id"]

    # creator1 gets 404 (not 403) so existence is not disclosed
    assert c1.get(f"/api/pos/{po_id}").status_code == 404
    assert c1.get(f"/api/pos/{po_id}/pdf").status_code == 404
    assert c1.get(f"/pos/{po_id}").status_code == 404
    assert c1.get(f"/pos/{po_id}/pdf").status_code == 404
    assert api_patch(c1, f"/api/pos/{po_id}", {"vendor_name": "Tampered"}).status_code == 404
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 404


def test_creator_cannot_approve_or_reject_via_direct_api(app):
    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")

    po_id = _create_draft_via_api(c1, "PO-2026-102")
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 200

    # Neither creator1 nor creator2 can approve or reject
    assert api_post(c1, f"/api/pos/{po_id}/approve").status_code == 403
    assert api_post(c2, f"/api/pos/{po_id}/approve").status_code == 403
    assert api_post(c2, f"/api/pos/{po_id}/reject", {"reason": "No"}).status_code == 403


def test_lead1_cannot_approve_or_reject_own_po(app):
    lead = auth_client(app, "lead1")
    approver = auth_client(app, "approver1")

    po_id = _create_draft_via_api(lead, "PO-2026-103")
    assert api_post(lead, f"/api/pos/{po_id}/submit").status_code == 200

    # Self-approval and self-rejection blocked with 403
    app_resp = api_post(lead, f"/api/pos/{po_id}/approve")
    assert app_resp.status_code == 403
    rej_resp = api_post(lead, f"/api/pos/{po_id}/reject", {"reason": "Self reject"})
    assert rej_resp.status_code == 403

    # Independent approver1 CAN approve lead1's PO
    ok_resp = api_post(approver, f"/api/pos/{po_id}/approve", {"remark": "Verified"})
    assert ok_resp.status_code == 200
    assert ok_resp.get_json()["status"] == "APPROVED"


def test_approver_cannot_modify_po_contents_or_view_private_drafts(app):
    c1 = auth_client(app, "creator1")
    approver = auth_client(app, "approver1")

    po_id = _create_draft_via_api(c1, "PO-2026-104")

    # Private draft of creator1 is hidden from approver1 (404)
    assert approver.get(f"/api/pos/{po_id}").status_code == 404
    assert api_patch(approver, f"/api/pos/{po_id}", {"vendor_name": "Hacked"}).status_code == 404

    # Once submitted, approver1 can view it, but STILL cannot modify PO contents (403)
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 200
    assert approver.get(f"/api/pos/{po_id}").status_code == 200
    assert api_patch(approver, f"/api/pos/{po_id}", {"vendor_name": "Hacked"}).status_code == 403
