"""Enterprise onboarding, Administrator management, audit history, and DRAFT PO archival."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from database.seed import PROTECTED_ASSIGNMENT_USERNAMES, hash_password
from models import (
    AdminAuditHistory,
    EmployeeAccessRequest,
    PurchaseOrder,
    User,
    db,
    utc_now,
)
from services.authorization import AuthorizationError, require_admin_role

_USERNAME_RE = re.compile(r"^[a-z][a-z0-9._-]{2,31}$")
_RESERVED_USERNAMES = frozenset({"admin", "administrator", "root", "system", "support", "null"})


def normalize_username(raw: str | None) -> str:
    """Normalize a username deterministically to stripped lowercase."""
    return (raw or "").strip().lower()


def validate_username_format(username: str) -> str | None:
    """Return error message if normalized username is invalid, else None."""
    if not username:
        return "Username is required."
    if not _USERNAME_RE.fullmatch(username):
        return (
            "Username must be 3–32 characters, start with a letter, and contain only "
            "lowercase letters, digits, dots, underscores, or hyphens."
        )
    if username in _RESERVED_USERNAMES:
        return "That username is reserved. Please choose another username."
    return None


def validate_password_strength(password: str | None) -> str | None:
    """Enforce baseline enterprise password complexity rules."""
    pw = password or ""
    if len(pw) < 8:
        return "Password must be at least 8 characters long."
    if len(pw) > 128:
        return "Password must not exceed 128 characters."
    if not re.search(r"[A-Z]", pw):
        return "Password must include at least one uppercase letter."
    if not re.search(r"[a-z]", pw):
        return "Password must include at least one lowercase letter."
    if not re.search(r"\d", pw):
        return "Password must include at least one digit."
    if not re.search(r"[^A-Za-z0-9]", pw):
        return "Password must include at least one special character."
    return None


def submit_access_request(
    *,
    full_name: str | None,
    username: str | None,
    password: str | None,
    confirm_password: str | None,
    reason: str | None,
    bcrypt_rounds: int = 12,
) -> EmployeeAccessRequest:
    """Validate an external employee onboarding request and store a bcrypt-hashed PENDING row."""
    clean_name = " ".join((full_name or "").strip().split())
    if len(clean_name) < 2 or len(clean_name) > 120:
        raise AuthorizationError("Full name must be between 2 and 120 characters.", 400)

    norm_username = normalize_username(username)
    uname_err = validate_username_format(norm_username)
    if uname_err:
        raise AuthorizationError(uname_err, 400)

    pw_err = validate_password_strength(password)
    if pw_err:
        raise AuthorizationError(pw_err, 400)
    if (password or "") != (confirm_password or ""):
        raise AuthorizationError("Password and confirm password do not match.", 400)

    clean_reason = (reason or "").strip()
    if len(clean_reason) > 500:
        raise AuthorizationError("Reason must not exceed 500 characters.", 400)

    # Check existing employee accounts and existing pending requests safely
    existing_user = db.session.execute(
        select(User.id).where(User.username == norm_username)
    ).scalar_one_or_none()
    if existing_user is not None:
        raise AuthorizationError(
            "This username is already taken or has an active request.", 409
        )

    existing_pending = db.session.execute(
        select(EmployeeAccessRequest.id).where(
            EmployeeAccessRequest.username == norm_username,
            EmployeeAccessRequest.status == "PENDING",
        )
    ).scalar_one_or_none()
    if existing_pending is not None:
        raise AuthorizationError(
            "An access request for this username is already pending administrator review.",
            409,
        )

    req = EmployeeAccessRequest(
        full_name=clean_name,
        username=norm_username,
        password_hash=hash_password(password or "", rounds=bcrypt_rounds),
        reason=clean_reason or None,
        status="PENDING",
        created_at=utc_now(),
    )
    try:
        db.session.add(req)
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise AuthorizationError(
            "An access request for this username is already pending administrator review.",
            409,
        ) from exc

    db.session.refresh(req)
    return req


def _resolve_role_assignment(role_key: str | None) -> tuple[bool, bool, str]:
    normalized = (role_key or "").strip().lower()
    mapping = {
        "creator": (True, False, "Creator"),
        "approver": (False, True, "Approver"),
        "lead": (True, True, "Creator + Approver (Lead)"),
        "creator_approver": (True, True, "Creator + Approver (Lead)"),
    }
    if normalized not in mapping:
        raise AuthorizationError(
            "Role assignment must be one of: Creator, Approver, or Lead (Creator + Approver).",
            400,
        )
    return mapping[normalized]


def approve_access_request(
    admin_user: User,
    request_id: int,
    *,
    role_key: str | None,
    remark: str | None = None,
) -> tuple[EmployeeAccessRequest, User]:
    """Atomically approve a PENDING access request, recheck uniqueness, create User, and log audit."""
    require_admin_role(admin_user)
    is_creator, is_approver, role_label = _resolve_role_assignment(role_key)
    clean_remark = (remark or "").strip() or None

    req = db.session.get(EmployeeAccessRequest, request_id)
    if req is None:
        raise AuthorizationError("Access request not found.", 404)
    if req.status != "PENDING":
        raise AuthorizationError(
            f"Access request is already {req.status.lower()} and cannot be approved again.",
            409,
        )

    now = utc_now()
    try:
        # Lock PENDING row atomically so concurrent admin approvals cannot both succeed
        lock_res = db.session.execute(
            update(EmployeeAccessRequest)
            .where(
                EmployeeAccessRequest.id == req.id,
                EmployeeAccessRequest.status == "PENDING",
            )
            .values(
                status="APPROVED",
                assigned_is_creator=is_creator,
                assigned_is_approver=is_approver,
                reviewed_by_id=admin_user.id,
                review_remark=clean_remark,
                reviewed_at=now,
            )
        )
        if lock_res.rowcount != 1:
            db.session.rollback()
            raise AuthorizationError(
                "This access request was already processed by another administrator.", 409
            )

        # Recheck username uniqueness before creating employee account
        taken_id = db.session.execute(
            select(User.id).where(User.username == req.username)
        ).scalar_one_or_none()
        if taken_id is not None:
            db.session.rollback()
            raise AuthorizationError(
                f"Cannot approve: username '{req.username}' is already occupied by an existing employee account.",
                409,
            )

        new_user = User(
            username=req.username,
            full_name=req.full_name,
            email=None,
            password_hash=req.password_hash,
            is_creator=is_creator,
            is_approver=is_approver,
            is_admin=False,
            is_active=True,
            created_at=now,
        )
        db.session.add(new_user)
        db.session.flush()

        db.session.execute(
            update(EmployeeAccessRequest)
            .where(EmployeeAccessRequest.id == req.id)
            .values(created_user_id=new_user.id)
        )
        db.session.add(
            AdminAuditHistory(
                actor_id=admin_user.id,
                action="ACCESS_REQUEST_APPROVED",
                target_user_id=new_user.id,
                access_request_id=req.id,
                details=f"Approved user '{new_user.username}' with role: {role_label}",
                remark=clean_remark,
                server_timestamp=now,
            )
        )
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise AuthorizationError(
            f"Cannot approve: username '{req.username}' conflicts with an existing account.",
            409,
        ) from exc

    db.session.expire_all()
    refreshed_req = db.session.get(EmployeeAccessRequest, req.id)
    refreshed_user = db.session.get(User, new_user.id)
    assert refreshed_req is not None and refreshed_user is not None
    return refreshed_req, refreshed_user


def reject_access_request(
    admin_user: User,
    request_id: int,
    *,
    reason: str | None,
) -> EmployeeAccessRequest:
    """Reject a PENDING employee access request with a mandatory reason."""
    require_admin_role(admin_user)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise AuthorizationError("A rejection reason is required.", 400)

    req = db.session.get(EmployeeAccessRequest, request_id)
    if req is None:
        raise AuthorizationError("Access request not found.", 404)
    if req.status != "PENDING":
        raise AuthorizationError(
            f"Access request is already {req.status.lower()} and cannot be rejected.",
            409,
        )

    now = utc_now()
    lock_res = db.session.execute(
        update(EmployeeAccessRequest)
        .where(
            EmployeeAccessRequest.id == req.id,
            EmployeeAccessRequest.status == "PENDING",
        )
        .values(
            status="REJECTED",
            reviewed_by_id=admin_user.id,
            review_remark=clean_reason,
            reviewed_at=now,
        )
    )
    if lock_res.rowcount != 1:
        db.session.rollback()
        raise AuthorizationError(
            "This access request was already processed by another administrator.", 409
        )

    db.session.add(
        AdminAuditHistory(
            actor_id=admin_user.id,
            action="ACCESS_REQUEST_REJECTED",
            access_request_id=req.id,
            details=f"Rejected access request for username '{req.username}'",
            remark=clean_reason,
            server_timestamp=now,
        )
    )
    db.session.commit()
    db.session.expire_all()
    refreshed = db.session.get(EmployeeAccessRequest, req.id)
    assert refreshed is not None
    return refreshed


def update_employee_roles(
    admin_user: User,
    target_user_id: int,
    *,
    is_creator: bool,
    is_approver: bool,
    is_admin: bool | None = None,
    remark: str | None = None,
) -> User:
    """Modify employee Creator/Approver (and safe Administrator) flags with lockout guards."""
    require_admin_role(admin_user)
    target = db.session.get(User, target_user_id)
    if target is None:
        raise AuthorizationError("Employee account not found.", 404)

    next_admin = target.is_admin if is_admin is None else bool(is_admin)
    next_creator = bool(is_creator)
    next_approver = bool(is_approver)

    if target.username in PROTECTED_ASSIGNMENT_USERNAMES and (
        next_creator != target.is_creator
        or next_approver != target.is_approver
        or next_admin != target.is_admin
    ):
        raise AuthorizationError(
            f"Mandatory assignment test account '{target.username}' roles cannot be modified.",
            403,
        )

    if target.id == admin_user.id and not next_admin:
        raise AuthorizationError(
            "Administrators cannot revoke their own Administrator privilege.", 400
        )

    if target.is_admin and not next_admin:
        active_admins = db.session.execute(
            select(func.count(User.id)).where(User.is_admin.is_(True), User.is_active.is_(True))
        ).scalar_one()
        if active_admins <= 1:
            raise AuthorizationError(
                "Cannot remove Administrator privilege from the last active Administrator.",
                409,
            )

    if not (next_creator or next_approver or next_admin):
        raise AuthorizationError(
            "Employee must hold at least one role (Creator, Approver, or Administrator).",
            400,
        )

    old_roles = ", ".join(target.role_labels()) or "None"
    target.is_creator = next_creator
    target.is_approver = next_approver
    target.is_admin = next_admin
    new_roles = ", ".join(target.role_labels()) or "None"

    db.session.add(
        AdminAuditHistory(
            actor_id=admin_user.id,
            action="USER_ROLE_UPDATED",
            target_user_id=target.id,
            details=f"Updated roles for '{target.username}': [{old_roles}] -> [{new_roles}]",
            remark=(remark or "").strip() or None,
            server_timestamp=utc_now(),
        )
    )
    db.session.commit()
    db.session.refresh(target)
    return target


def set_employee_active_status(
    admin_user: User,
    target_user_id: int,
    *,
    is_active: bool,
    remark: str | None = None,
) -> User:
    """Activate or deactivate an employee account with protected-account and last-admin guards."""
    require_admin_role(admin_user)
    target = db.session.get(User, target_user_id)
    if target is None:
        raise AuthorizationError("Employee account not found.", 404)

    next_active = bool(is_active)
    if target.id == admin_user.id and not next_active:
        raise AuthorizationError("Administrators cannot deactivate their own account.", 400)

    if target.username in PROTECTED_ASSIGNMENT_USERNAMES and not next_active:
        raise AuthorizationError(
            f"Mandatory assignment test account '{target.username}' cannot be deactivated or deleted.",
            403,
        )

    if target.is_admin and target.is_active and not next_active:
        active_admins = db.session.execute(
            select(func.count(User.id)).where(User.is_admin.is_(True), User.is_active.is_(True))
        ).scalar_one()
        if active_admins <= 1:
            raise AuthorizationError(
                "Cannot deactivate the last active Administrator account.", 409
            )

    target.is_active = next_active
    action = "USER_ACTIVATED" if next_active else "USER_DEACTIVATED"
    db.session.add(
        AdminAuditHistory(
            actor_id=admin_user.id,
            action=action,
            target_user_id=target.id,
            details=f"{'Activated' if next_active else 'Deactivated'} employee account '{target.username}'",
            remark=(remark or "").strip() or None,
            server_timestamp=utc_now(),
        )
    )
    db.session.commit()
    db.session.refresh(target)
    return target


def soft_delete_draft_po(
    user: User,
    po_id: int,
    *,
    reason: str | None = None,
) -> PurchaseOrder:
    """Soft-delete ONLY the owning creator's DRAFT PO, preserving po_number uniqueness & PDF/audit integrity.

    Strictly forbids deleting SUBMITTED, REJECTED, or APPROVED POs per assignment precedence rules.
    Administrators cannot bypass ownership or PO lifecycle rules.
    """
    po = db.session.execute(
        select(PurchaseOrder).where(
            PurchaseOrder.id == po_id,
            PurchaseOrder.is_deleted.is_(False),
        )
    ).scalar_one_or_none()

    if po is None:
        raise AuthorizationError("Purchase order not found.", 404)

    if po.creator_id != user.id:
        if user.is_approver and po.status in ("SUBMITTED", "APPROVED", "REJECTED"):
            raise AuthorizationError(
                "Approvers cannot delete another creator's purchase order.", 403
            )
        if user.is_admin and not user.is_creator:
            raise AuthorizationError(
                "Administrators cannot delete purchase orders owned by creators.", 403
            )
        raise AuthorizationError("Purchase order not found.", 404)

    if not user.is_creator:
        raise AuthorizationError("Creator role is required to delete a purchase order.", 403)

    if po.status == "SUBMITTED":
        raise AuthorizationError(
            "Submitted purchase orders cannot be deleted or withdrawn once submitted for Finance review.",
            409,
        )
    if po.status == "REJECTED":
        raise AuthorizationError(
            "Rejected purchase orders cannot be deleted; please correct and resubmit the same PO.",
            409,
        )
    if po.status != "DRAFT":
        raise AuthorizationError(
            f"Purchase order in status {po.status} is permanently locked and cannot be deleted.",
            409,
        )

    now = utc_now()
    clean_reason = (reason or "").strip() or None
    res = db.session.execute(
        update(PurchaseOrder)
        .where(
            PurchaseOrder.id == po.id,
            PurchaseOrder.creator_id == user.id,
            PurchaseOrder.status == "DRAFT",
            PurchaseOrder.is_deleted.is_(False),
        )
        .values(
            is_deleted=True,
            deleted_at=now,
            deleted_by_id=user.id,
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        db.session.rollback()
        raise AuthorizationError(
            "Purchase order could not be deleted because its status changed concurrently.",
            409,
        )

    db.session.add(
        AdminAuditHistory(
            actor_id=user.id,
            action="PO_DRAFT_DELETED",
            target_po_id=po.id,
            details=(
                f"Soft-deleted DRAFT PO #{po.id}"
                + (f" ({po.po_number})" if po.po_number else "")
            ),
            remark=clean_reason,
            server_timestamp=now,
        )
    )
    db.session.commit()
    db.session.expire_all()
    return po
