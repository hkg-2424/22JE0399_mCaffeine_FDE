"""Finance approval and rejection routes."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, g, jsonify, redirect, request, url_for

from routes.purchase_orders import serialize_po
from services.authorization import (
    get_authorized_po_for_view,
    login_required_api,
    login_required_page,
)
from services.workflow import approve_po, reject_po

approvals_bp = Blueprint("approvals", __name__)


@approvals_bp.post("/api/pos/<int:po_id>/approve")
@login_required_api
def api_approve_po(po_id: int):
    data = request.get_json(silent=True) or {}
    po = approve_po(g.current_user, po_id, remark=data.get("remark"))
    current_app.logger.info(
        "PO approved: po_id=%s actor=%s", po.id, g.current_user.username
    )
    loaded = get_authorized_po_for_view(g.current_user, po.id)
    return jsonify(serialize_po(loaded, g.current_user)), 200


@approvals_bp.post("/api/pos/<int:po_id>/reject")
@login_required_api
def api_reject_po(po_id: int):
    data = request.get_json(silent=True) or {}
    reason = data.get("reason") if "reason" in data else data.get("remark")
    po = reject_po(g.current_user, po_id, reason=reason)
    current_app.logger.info(
        "PO rejected: po_id=%s actor=%s", po.id, g.current_user.username
    )
    loaded = get_authorized_po_for_view(g.current_user, po.id)
    return jsonify(serialize_po(loaded, g.current_user)), 200


@approvals_bp.post("/pos/<int:po_id>/approve")
@login_required_page
def approve_po_page(po_id: int):
    remark = request.form.get("remark")
    po = approve_po(g.current_user, po_id, remark=remark)
    current_app.logger.info(
        "PO approved via UI: po_id=%s actor=%s", po.id, g.current_user.username
    )
    flash(f"Purchase order {po.po_number or f'#{po.id}'} approved.", "success")
    return redirect(url_for("po.detail_po_page", po_id=po.id))


@approvals_bp.post("/pos/<int:po_id>/reject")
@login_required_page
def reject_po_page(po_id: int):
    reason = request.form.get("reason")
    po = reject_po(g.current_user, po_id, reason=reason)
    current_app.logger.info(
        "PO rejected via UI: po_id=%s actor=%s", po.id, g.current_user.username
    )
    flash(f"Purchase order {po.po_number or f'#{po.id}'} rejected.", "warning")
    return redirect(url_for("po.detail_po_page", po_id=po.id))
