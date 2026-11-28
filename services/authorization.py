"""Server-side authentication and resource authorization guards.

All authorization decisions originate from the authenticated user record in the
database, never from client-supplied user IDs, creator IDs, roles, or statuses.
"""

from __future__ import annotations

from functools import wraps

from flask import g, jsonify, redirect, request, session, url_for
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from models import POActionHistory, PurchaseOrder, User, db


class AuthorizationError(Exception):
    """Domain authorization/state error mapped cleanly to HTTP status codes."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def load_current_user() -> User | None:
    """Load active authenticated User row from session['user_id'] into flask.g."""
    user_id = session.get("user_id")
    if not user_id:
        g.current_user = None
        return None
    user = db.session.get(User, user_id)
    if user is None or not user.is_active:
        session.clear()
        g.current_user = None
        return None
    g.current_user = user
    return user


def login_required_api(view_func):
    """Require an authenticated user for JSON API endpoints (returns HTTP 401)."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if getattr(g, "current_user", None) is None:
            return jsonify({"error": "Authentication required."}), 401
        return view_func(*args, **kwargs)

    return wrapped


def login_required_page(view_func):
    """Require an authenticated user for browser pages (redirects to /login)."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if getattr(g, "current_user", None) is None:
            return redirect(url_for("auth.login_page", next=request.path))
        return view_func(*args, **kwargs)

    return wrapped


def require_creator_role(user: User) -> None:
    """Ensure user holds Creator permission (HTTP 403 otherwise)."""
    if not user.is_creator:
        raise AuthorizationError("Creator role is required for this action.", 403)


def require_approver_role(user: User) -> None:
    """Ensure user holds Approver permission (HTTP 403 otherwise)."""
    if not user.is_approver:
        raise AuthorizationError("Only Approvers may approve or reject purchase orders.", 403)


def require_admin_role(user: User) -> None:
    """Ensure active user holds Administrator permission (HTTP 403 otherwise)."""
    if not user.is_admin or not user.is_active:
        raise AuthorizationError("Administrator role is required for this action.", 403)


def _load_po_with_relations(po_id: int) -> PurchaseOrder | None:
    stmt = (
        select(PurchaseOrder)
        .options(
            selectinload(PurchaseOrder.creator),
            selectinload(PurchaseOrder.line_items),
            selectinload(PurchaseOrder.action_history).selectinload(POActionHistory.actor),
        )
        .where(PurchaseOrder.id == po_id, PurchaseOrder.is_deleted.is_(False))
    )
    return db.session.execute(stmt).scalar_one_or_none()


def approver_acted_on_po(user: User, po: PurchaseOrder) -> bool:
    """Return True if the approver previously approved or rejected this PO."""
    return any(
        entry.actor_id == user.id and entry.action in ("APPROVE", "REJECT")
        for entry in po.action_history
    )


def get_authorized_po_for_view(user: User, po_id: int) -> PurchaseOrder:
    """Fetch a PO if the user is allowed to view it and its PDF/audit history.

    Policy:
    - Creators may view their own POs in any status.
    - Approvers may view any SUBMITTED PO, plus previously decided POs on which
      they personally acted (read-only).
    - Other creators' private DRAFTs (or any inaccessible PO) return HTTP 404
      so existence of another creator's PO is never disclosed.
    """
    po = _load_po_with_relations(po_id)
    if po is None:
        raise AuthorizationError("Purchase order not found.", 404)

    if po.creator_id == user.id and user.is_creator:
        return po

    if user.is_approver:
        if po.status == "SUBMITTED" or approver_acted_on_po(user, po):
            return po

    raise AuthorizationError("Purchase order not found.", 404)


def get_authorized_po_for_creator_mutation(user: User, po_id: int) -> PurchaseOrder:
    """Fetch a PO that the user intends to edit or submit as its Creator.

    - Non-creator or non-owner on a SUBMITTED/decided PO they can see -> 403.
    - Non-owner on another creator's private PO -> 404 (prevents IDOR discovery).
    - Owner trying to edit/submit when status is SUBMITTED or APPROVED -> 409.
    """
    po = _load_po_with_relations(po_id)
    if po is None:
        raise AuthorizationError("Purchase order not found.", 404)

    if po.creator_id != user.id:
        if user.is_approver and (po.status == "SUBMITTED" or approver_acted_on_po(user, po)):
            raise AuthorizationError("Approvers cannot modify another creator's purchase order.", 403)
        raise AuthorizationError("Purchase order not found.", 404)

    if not user.is_creator:
        raise AuthorizationError("Creator role is required to modify this purchase order.", 403)

    if po.status not in ("DRAFT", "REJECTED"):
        raise AuthorizationError(
            f"Purchase order in status {po.status} is locked and cannot be modified or submitted.",
            409,
        )

    return po


def get_authorized_po_for_decision(user: User, po_id: int) -> PurchaseOrder:
    """Fetch a PO that an Approver intends to approve or reject.

    Enforces:
    1. User must be an Approver (403).
    2. User must NOT be the PO creator, including dual-role lead1 (403).
    3. PO must currently be SUBMITTED (409 otherwise).
    """
    require_approver_role(user)

    po = _load_po_with_relations(po_id)
    if po is None:
        raise AuthorizationError("Purchase order not found.", 404)

    if po.creator_id == user.id:
        raise AuthorizationError(
            "Self-approval is forbidden: you cannot approve or reject your own purchase order.",
            403,
        )

    if po.status != "SUBMITTED":
        raise AuthorizationError(
            f"Cannot decide a purchase order in status {po.status}; only SUBMITTED POs can be decided.",
            409,
        )

    return po
