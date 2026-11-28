"""Authentication routes for browser sessions and JSON API clients."""

from __future__ import annotations

from urllib.parse import urlparse

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import generate_csrf
from sqlalchemy import or_, select

from database.seed import verify_password
from models import User, db
from services.admin_service import submit_access_request
from services.authorization import login_required_api
from services.rate_limit import rate_limiter
from services.spa import render_react_spa, should_serve_react_spa

auth_bp = Blueprint("auth", __name__)


def _is_safe_redirect(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.netloc and not parsed.scheme and target.startswith("/")


def _authenticate_user(identifier: str | None, password: str | None) -> User | None:
    ident = (identifier or "").strip().lower()
    if not ident or not password:
        return None
    user = db.session.execute(
        select(User).where(or_(User.username == ident, User.email == ident))
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


@auth_bp.get("/login")
def login_page():
    if should_serve_react_spa():
        return render_react_spa()
    if getattr(g, "current_user", None) is not None:
        return redirect(url_for("po.dashboard"))
    return render_template("login.html", next_url=request.args.get("next", ""))


@auth_bp.post("/login")
def login_submit():
    identifier = request.form.get("username") or request.form.get("email")
    password = request.form.get("password")
    next_url = request.form.get("next") or request.args.get("next")

    user = _authenticate_user(identifier, password)
    if user is None:
        current_app.logger.warning(
            "Failed login attempt for identifier=%r", (identifier or "").strip()[:64]
        )
        flash("Invalid username/email or password.", "danger")
        return render_template("login.html", next_url=next_url or ""), 401

    session.clear()
    session["user_id"] = user.id
    session.permanent = True
    current_app.logger.info("User logged in: username=%s", user.username)
    if _is_safe_redirect(next_url):
        return redirect(next_url)
    return redirect(url_for("po.dashboard"))


@auth_bp.post("/logout")
def logout_submit():
    user = getattr(g, "current_user", None)
    if user is not None:
        current_app.logger.info("User logged out: username=%s", user.username)
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login_page"))


@auth_bp.get("/api/csrf-token")
def api_csrf_token():
    return jsonify({"csrf_token": generate_csrf()}), 200


@auth_bp.post("/api/login")
def api_login():
    data = request.get_json(silent=True) or request.form
    identifier = data.get("username") or data.get("email") or data.get("identifier")
    password = data.get("password")

    user = _authenticate_user(identifier, password)
    if user is None:
        current_app.logger.warning(
            "API failed login attempt for identifier=%r", (identifier or "").strip()[:64]
        )
        return jsonify({"error": "Invalid username/email or password."}), 401

    session.clear()
    session["user_id"] = user.id
    session.permanent = True
    current_app.logger.info("API login succeeded: username=%s", user.username)
    return jsonify({"user": user.to_dict()}), 200


@auth_bp.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"message": "Logged out."}), 200


@auth_bp.get("/api/me")
@login_required_api
def api_me():
    return jsonify({"user": g.current_user.to_dict()}), 200


@auth_bp.get("/request-access")
def request_access_page():
    if should_serve_react_spa():
        return render_react_spa()
    return redirect(url_for("auth.login_page"))


@auth_bp.post("/api/access-requests")
def api_submit_access_request():
    if current_app.config.get("RATE_LIMIT_ENABLED", True):
        ip = request.remote_addr or "unknown"
        allowed, retry_after = rate_limiter.allow(f"access_req:{ip}", limit=10, window_seconds=60)
        if not allowed:
            return (
                jsonify(
                    {
                        "error": f"Too many access requests. Please try again in {retry_after} seconds."
                    }
                ),
                429,
            )

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    forbidden_keys = {"is_admin", "is_creator", "is_approver", "is_active", "status", "roles", "role"}
    if any(k in data for k in forbidden_keys):
        return jsonify({"error": "Applicants cannot assign roles or account status."}), 403

    req = submit_access_request(
        full_name=data.get("full_name"),
        username=data.get("username"),
        password=data.get("password"),
        confirm_password=data.get("confirm_password"),
        reason=data.get("reason"),
        bcrypt_rounds=int(current_app.config.get("BCRYPT_ROUNDS", 12)),
    )
    current_app.logger.info("Access request created: id=%s username=%s", req.id, req.username)
    return (
        jsonify(
            {
                "id": req.id,
                "full_name": req.full_name,
                "username": req.username,
                "status": req.status,
                "message": "Your access request has been submitted and is awaiting Administrator approval.",
            }
        ),
        201,
    )
