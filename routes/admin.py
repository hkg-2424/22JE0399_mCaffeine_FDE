"""Administrator routes for employee onboarding, role management, and audit history."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from database.seed import PROTECTED_ASSIGNMENT_USERNAMES
from models import AdminAuditHistory, EmployeeAccessRequest, PurchaseOrder, User, db
from services.admin_service import (
    approve_access_request,
    reject_access_request,
    set_employee_active_status,
    update_employee_roles,
)
from services.authorization import (
    login_required_api,
    login_required_page,
    require_admin_role,
)
from services.spa import render_react_spa, should_serve_react_spa
from services.validation import format_date_ddmmyyyy, format_inr, format_timestamp_ist

admin_bp = Blueprint("admin", __name__)


def _serialize_access_request(req: EmployeeAccessRequest) -> dict:
    """Serialize an onboarding access request without ever exposing password_hash."""
    assigned_role: str | None = None
    if req.assigned_is_creator and req.assigned_is_approver:
        assigned_role = "Creator + Approver (Lead)"
    elif req.assigned_is_creator:
        assigned_role = "Creator"
    elif req.assigned_is_approver:
        assigned_role = "Approver"

    return {
        "id": req.id,
        "full_name": req.full_name,
        "username": req.username,
        "reason": req.reason,
        "status": req.status,
        "assigned_role": assigned_role,
        "reviewed_by_username": req.reviewed_by.username if req.reviewed_by else None,
        "review_remark": req.review_remark,
        "created_at": req.created_at.isoformat() if req.created_at else None,
        "created_at_ist": format_timestamp_ist(req.created_at),
        "reviewed_at": req.reviewed_at.isoformat() if req.reviewed_at else None,
        "reviewed_at_ist": format_timestamp_ist(req.reviewed_at) if req.reviewed_at else "—",
    }


def _serialize_employee(u: User) -> dict:
    """Serialize User record safely (no password_hash)."""
    payload = u.to_dict()
    payload["protected"] = u.username in PROTECTED_ASSIGNMENT_USERNAMES
    payload["created_at_ist"] = format_timestamp_ist(u.created_at)
    return payload


def _serialize_admin_audit(entry: AdminAuditHistory) -> dict:
    return {
        "id": entry.id,
        "actor_id": entry.actor_id,
        "actor_username": entry.actor.username if entry.actor else None,
        "action": entry.action,
        "target_user_id": entry.target_user_id,
        "target_username": entry.target_user.username if entry.target_user else None,
        "access_request_id": entry.access_request_id,
        "target_po_id": entry.target_po_id,
        "details": entry.details,
        "remark": entry.remark,
        "server_timestamp": entry.server_timestamp.isoformat() if entry.server_timestamp else None,
        "server_timestamp_ist": format_timestamp_ist(entry.server_timestamp),
    }


@admin_bp.get("/admin")
@login_required_page
def admin_dashboard_page():
    require_admin_role(g.current_user)
    if should_serve_react_spa():
        return render_react_spa()
    return jsonify({"message": "Admin console active"}), 200


@admin_bp.get("/api/admin/overview")
@login_required_api
def api_admin_overview():
    require_admin_role(g.current_user)
    q = (request.args.get("q") or "").strip().lower()

    req_stmt = (
        select(EmployeeAccessRequest)
        .options(selectinload(EmployeeAccessRequest.reviewed_by))
        .order_by(EmployeeAccessRequest.created_at.desc(), EmployeeAccessRequest.id.desc())
    )
    user_stmt = select(User).order_by(User.created_at.asc(), User.id.asc())
    if q:
        like = f"%{q}%"
        req_stmt = req_stmt.where(
            or_(
                EmployeeAccessRequest.username.ilike(like),
                EmployeeAccessRequest.full_name.ilike(like),
            )
        )
        user_stmt = user_stmt.where(
            or_(User.username.ilike(like), User.full_name.ilike(like), User.email.ilike(like))
        )

    requests_list = db.session.execute(req_stmt).scalars().all()
    users_list = db.session.execute(user_stmt).scalars().all()

    audit_list = (
        db.session.execute(
            select(AdminAuditHistory)
            .options(
                selectinload(AdminAuditHistory.actor),
                selectinload(AdminAuditHistory.target_user),
            )
            .order_by(AdminAuditHistory.server_timestamp.desc(), AdminAuditHistory.id.desc())
            .limit(150)
        )
        .scalars()
        .all()
    )

    # Counts computed from full unfiltered database state
    req_counts_rows = db.session.execute(
        select(EmployeeAccessRequest.status, func.count(EmployeeAccessRequest.id)).group_by(
            EmployeeAccessRequest.status
        )
    ).all()
    req_counts = {"PENDING": 0, "APPROVED": 0, "REJECTED": 0}
    for st, cnt in req_counts_rows:
        if st in req_counts:
            req_counts[st] = int(cnt)

    active_employees = db.session.execute(
        select(func.count(User.id)).where(User.is_active.is_(True))
    ).scalar_one()
    deactivated_employees = db.session.execute(
        select(func.count(User.id)).where(User.is_active.is_(False))
    ).scalar_one()

    po_rows = (
        db.session.execute(
            select(PurchaseOrder)
            .options(selectinload(PurchaseOrder.creator))
            .order_by(PurchaseOrder.updated_at.desc(), PurchaseOrder.id.desc())
            .limit(100)
        )
        .scalars()
        .all()
    )
    po_summary = [
        {
            "id": po.id,
            "po_number": po.po_number,
            "po_date_display": format_date_ddmmyyyy(po.po_date),
            "vendor_name": po.vendor_name,
            "document_total_formatted": format_inr(po.document_total_paise),
            "status": po.status,
            "is_deleted": bool(po.is_deleted),
            "creator_username": po.creator.username if po.creator else None,
            "extraction_method": po.extraction_method,
            "updated_at_ist": format_timestamp_ist(po.updated_at),
        }
        for po in po_rows
    ]

    return (
        jsonify(
            {
                "counts": {
                    "pending_requests": req_counts["PENDING"],
                    "approved_requests": req_counts["APPROVED"],
                    "rejected_requests": req_counts["REJECTED"],
                    "active_employees": int(active_employees),
                    "deactivated_employees": int(deactivated_employees),
                },
                "access_requests": [_serialize_access_request(r) for r in requests_list],
                "employees": [_serialize_employee(u) for u in users_list],
                "audit_history": [_serialize_admin_audit(a) for a in audit_list],
                "po_overview": po_summary,
            }
        ),
        200,
    )


@admin_bp.post("/api/admin/access-requests/<int:req_id>/approve")
@login_required_api
def api_approve_access_request(req_id: int):
    data = request.get_json(silent=True) or {}
    req_obj, new_user = approve_access_request(
        g.current_user,
        req_id,
        role_key=data.get("role"),
        remark=data.get("remark"),
    )
    current_app.logger.info(
        "Admin approved access request: admin=%s request_id=%s new_user=%s",
        g.current_user.username,
        req_obj.id,
        new_user.username,
    )
    return (
        jsonify(
            {
                "request": _serialize_access_request(req_obj),
                "employee": _serialize_employee(new_user),
            }
        ),
        200,
    )


@admin_bp.post("/api/admin/access-requests/<int:req_id>/reject")
@login_required_api
def api_reject_access_request(req_id: int):
    data = request.get_json(silent=True) or {}
    req_obj = reject_access_request(
        g.current_user,
        req_id,
        reason=data.get("reason"),
    )
    current_app.logger.info(
        "Admin rejected access request: admin=%s request_id=%s",
        g.current_user.username,
        req_obj.id,
    )
    return jsonify({"request": _serialize_access_request(req_obj)}), 200


@admin_bp.patch("/api/admin/users/<int:user_id>/roles")
@login_required_api
def api_update_employee_roles(user_id: int):
    data = request.get_json(silent=True) or {}
    updated = update_employee_roles(
        g.current_user,
        user_id,
        is_creator=bool(data.get("is_creator", False)),
        is_approver=bool(data.get("is_approver", False)),
        is_admin=data.get("is_admin") if "is_admin" in data else None,
        remark=data.get("remark"),
    )
    current_app.logger.info(
        "Admin updated employee roles: admin=%s target=%s roles=%s",
        g.current_user.username,
        updated.username,
        updated.role_labels(),
    )
    return jsonify({"employee": _serialize_employee(updated)}), 200


@admin_bp.patch("/api/admin/users/<int:user_id>/status")
@login_required_api
def api_set_employee_status(user_id: int):
    data = request.get_json(silent=True) or {}
    if "is_active" not in data or not isinstance(data.get("is_active"), bool):
        return jsonify({"error": "Boolean 'is_active' field is required."}), 400

    updated = set_employee_active_status(
        g.current_user,
        user_id,
        is_active=data["is_active"],
        remark=data.get("remark"),
    )
    current_app.logger.info(
        "Admin updated employee active status: admin=%s target=%s is_active=%s",
        g.current_user.username,
        updated.username,
        updated.is_active,
    )
    return jsonify({"employee": _serialize_employee(updated)}), 200
