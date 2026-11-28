"""Workflow state machine, audit history, concurrency, and health check tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from models import POActionHistory, db
from services.authorization import AuthorizationError
from services.workflow import approve_po
from tests.conftest import api_patch, api_post, auth_client


def _valid_po_payload(po_number: str = "PO-2026-301") -> dict:
    return {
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
    }


def test_invalid_state_transitions_and_locks(app):
    c1 = auth_client(app, "creator1")
    approver = auth_client(app, "approver1")

    po_id = api_post(c1, "/api/pos", _valid_po_payload("PO-2026-301")).get_json()["id"]

    # Draft cannot be approved or rejected
    assert api_post(approver, f"/api/pos/{po_id}/approve").status_code == 409
    assert api_post(approver, f"/api/pos/{po_id}/reject", {"reason": "Nope"}).status_code == 409

    # Submit succeeds and creates 1 SUBMIT audit entry
    sub = api_post(c1, f"/api/pos/{po_id}/submit")
    assert sub.status_code == 200
    assert sub.get_json()["status"] == "SUBMITTED"
    assert len(sub.get_json()["action_history"]) == 1
    assert sub.get_json()["action_history"][0]["action"] == "SUBMIT"

    # Submitted PO cannot be edited
    assert api_patch(c1, f"/api/pos/{po_id}", _valid_po_payload("PO-2026-301")).status_code == 409

    # Rejection without reason fails (400) and adds no audit entry
    assert api_post(approver, f"/api/pos/{po_id}/reject", {"reason": "   "}).status_code == 400
    assert len(approver.get(f"/api/pos/{po_id}").get_json()["action_history"]) == 1

    # Valid approval succeeds, locks PO, and blocks second approval (409)
    app1 = api_post(approver, f"/api/pos/{po_id}/approve", {"remark": "LGTM"})
    assert app1.status_code == 200
    assert app1.get_json()["status"] == "APPROVED"
    assert len(app1.get_json()["action_history"]) == 2
    assert app1.get_json()["action_history"][1]["action"] == "APPROVE"

    app2 = api_post(approver, f"/api/pos/{po_id}/approve")
    assert app2.status_code == 409
    assert api_patch(c1, f"/api/pos/{po_id}", _valid_po_payload("PO-2026-301")).status_code == 409
    assert len(approver.get(f"/api/pos/{po_id}").get_json()["action_history"]) == 2


def test_reject_correct_and_resubmit_same_po(app):
    c1 = auth_client(app, "creator1")
    approver = auth_client(app, "approver1")

    po_id = api_post(c1, "/api/pos", _valid_po_payload("PO-2026-302")).get_json()["id"]
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 200

    rej = api_post(approver, f"/api/pos/{po_id}/reject", {"reason": "Fix vendor GST name"})
    assert rej.status_code == 200
    assert rej.get_json()["status"] == "REJECTED"

    # Creator edits same PO and resubmits
    upd = api_patch(
        c1,
        f"/api/pos/{po_id}",
        {**_valid_po_payload("PO-2026-302"), "vendor_name": "ABC Industries Pvt Ltd"},
    )
    assert upd.status_code == 200
    resub = api_post(c1, f"/api/pos/{po_id}/submit", {"remark": "Updated vendor name"})
    assert resub.status_code == 200
    body = resub.get_json()
    assert body["id"] == po_id
    assert body["status"] == "SUBMITTED"
    assert [h["action"] for h in body["action_history"]] == ["SUBMIT", "REJECT", "RESUBMIT"]


def test_concurrent_approvals_only_one_succeeds(app):
    c1 = auth_client(app, "creator1")
    po_id = api_post(c1, "/api/pos", _valid_po_payload("PO-2026-303")).get_json()["id"]
    assert api_post(c1, f"/api/pos/{po_id}/submit").status_code == 200

    def _try_approve(_i: int) -> int:
        c = auth_client(app, "approver1")
        return api_post(c, f"/api/pos/{po_id}/approve").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(_try_approve, [1, 2]))

    assert sorted(statuses) == [200, 409]
    with app.app_context():
        actions = (
            db.session.execute(
                select(POActionHistory).where(
                    POActionHistory.po_id == po_id, POActionHistory.action == "APPROVE"
                )
            )
            .scalars()
            .all()
        )
        assert len(actions) == 1


def test_health_endpoint_ok_and_503_on_db_failure(app, client, monkeypatch):
    ok = client.get("/health")
    assert ok.status_code == 200
    assert ok.get_json() == {"status": "ok", "database": "connected"}

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated DB outage")

    monkeypatch.setattr(db.session, "execute", _boom)
    fail = client.get("/health")
    assert fail.status_code == 503
    body = fail.get_json()
    assert body == {"status": "error", "database": "unreachable"}
