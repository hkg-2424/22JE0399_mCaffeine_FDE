"""PEP Procurement Hub Flask application factory."""

from __future__ import annotations

import logging
import sys
import uuid
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request, send_from_directory
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from database.migrations import apply_backward_compatible_migrations
from database.seed import seed_demo_users
from models import db
from routes.admin import admin_bp
from routes.approvals import approvals_bp
from routes.auth import auth_bp
from routes.health import health_bp
from routes.purchase_orders import po_bp
from services.authorization import AuthorizationError, load_current_user
from services.spa import FRONTEND_DIST_DIR
from services.validation import (
    format_date_ddmmyyyy,
    format_inr,
    format_quantity,
    format_timestamp_ist,
    paise_to_inr_str,
)

csrf = CSRFProtect()


class RequestIdFilter(logging.Filter):
    """Inject current HTTP request_id into structured log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.request_id = getattr(g, "request_id", "-")
        except RuntimeError:
            record.request_id = "-"
        return True


def _configure_logging(app: Flask) -> None:
    level = getattr(logging, app.config.get("LOG_LEVEL", "INFO"), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(level)
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)sZ %(levelname)s [req=%(request_id)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    )
    app.logger.handlers.clear()
    app.logger.addHandler(handler)
    app.logger.setLevel(level)
    app.logger.propagate = False


def _wants_json_response() -> bool:
    return request.path.startswith("/api/") or (
        request.accept_mimetypes.best == "application/json"
        and not request.accept_mimetypes.accept_html
    )


def create_app(config_object: type[Config] | Config = Config, auto_init_db: bool = True) -> Flask:
    """Create and configure the PEP Procurement Hub WSGI application."""
    app = Flask(__name__)
    app.config.from_object(config_object)

    if (
        app.config.get("IS_PRODUCTION")
        and not app.config.get("TESTING")
        and app.config.get("SECRET_KEY") in (None, "", "dev-only-insecure-secret-change-me")
    ):
        raise RuntimeError("SECRET_KEY environment variable must be set in production.")

    # Support Render's reverse proxy headers (X-Forwarded-Proto, X-Forwarded-For)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    _configure_logging(app)

    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite:///"):
        db_file = Path(app.config["SQLALCHEMY_DATABASE_URI"].replace("sqlite:///", ""))
        db_file.parent.mkdir(parents=True, exist_ok=True)

    db.init_app(app.config["SQLALCHEMY_DATABASE_URI"])
    csrf.init_app(app)

    if auto_init_db:
        with app.app_context():
            try:
                db.create_all()
                if db.engine is not None:
                    apply_backward_compatible_migrations(db.engine)
                seed_demo_users(config_object, reset_passwords=False)
            except Exception as exc:
                # Allow app boot so /health accurately reports 503 if DB is temporarily unreachable
                app.logger.error("Startup DB initialization warning: %s", type(exc).__name__)

    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(po_bp)
    app.register_blueprint(approvals_bp)
    app.register_blueprint(admin_bp)

    @app.get("/assets/<path:filename>")
    def serve_spa_assets(filename: str):
        assets_dir = FRONTEND_DIST_DIR / "assets"
        resp = send_from_directory(assets_dir, filename)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp

    # Jinja template filters for consistent DD-MM-YYYY, IST, and INR formatting
    app.jinja_env.filters["ddmmyyyy"] = format_date_ddmmyyyy
    app.jinja_env.filters["ist"] = format_timestamp_ist
    app.jinja_env.filters["inr"] = format_inr
    app.jinja_env.filters["inr_plain"] = paise_to_inr_str
    app.jinja_env.filters["qty"] = format_quantity

    @app.before_request
    def _before_request() -> None:
        g.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        load_current_user()

    @app.after_request
    def _after_request(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if hasattr(g, "request_id"):
            response.headers["X-Request-ID"] = g.request_id
        return response

    @app.teardown_appcontext
    def _shutdown_session(_exc=None) -> None:
        if db.session is not None:
            db.session.remove()

    # Centralized Error Handlers (no stack traces or secrets exposed to users)
    @app.errorhandler(AuthorizationError)
    def _handle_auth_error(exc: AuthorizationError):
        app.logger.warning(
            "Authorization/state denial status=%s path=%s msg=%s",
            exc.status_code,
            request.path,
            exc.message,
        )
        if _wants_json_response():
            return jsonify({"error": exc.message}), exc.status_code
        template = f"errors/{exc.status_code}.html"
        if exc.status_code not in (400, 403, 404, 409):
            template = "errors/500.html"
        return render_template(template, message=exc.message), exc.status_code

    @app.errorhandler(CSRFError)
    def _handle_csrf_error(exc: CSRFError):
        app.logger.warning("CSRF validation failed on path=%s", request.path)
        if _wants_json_response():
            return jsonify({"error": "CSRF token missing or invalid."}), 400
        return (
            render_template(
                "errors/400.html",
                message="Your form session expired or CSRF token was invalid. Please reload and try again.",
            ),
            400,
        )

    @app.errorhandler(RequestEntityTooLarge)
    def _handle_file_too_large(_exc):
        msg = f"Uploaded file exceeds the {app.config['MAX_UPLOAD_MB']} MB limit."
        if _wants_json_response():
            return jsonify({"error": msg}), 413
        return render_template("errors/400.html", message=msg), 413

    @app.errorhandler(HTTPException)
    def _handle_http_exception(exc: HTTPException):
        code = exc.code or 500
        if _wants_json_response():
            return jsonify({"error": exc.description}), code
        template = f"errors/{code}.html" if code in (400, 403, 404, 409) else "errors/500.html"
        return render_template(template, message=exc.description), code

    @app.errorhandler(Exception)
    def _handle_unexpected_error(exc: Exception):
        app.logger.exception("Unhandled error on %s %s: %s", request.method, request.path, type(exc).__name__)
        if _wants_json_response():
            return jsonify({"error": "An unexpected server error occurred."}), 500
        return (
            render_template(
                "errors/500.html",
                message="Something went wrong on the server. Please try again or contact support with your Request ID.",
            ),
            500,
        )

    return app


# Expose module-level WSGI callable so both `gunicorn app:app` and `gunicorn "app:create_app()"` work.
app = None if "pytest" in sys.modules else create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
