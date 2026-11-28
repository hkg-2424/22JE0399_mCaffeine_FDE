"""Database-backed health check endpoint."""

from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from models import db

health_bp = Blueprint("health", __name__)


@health_bp.get("/health")
def health_check():
    """Execute a real lightweight DB query; never leak connection strings or traces."""
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok", "database": "connected"}), 200
    except Exception as exc:
        current_app.logger.error("Health check database probe failed: %s", type(exc).__name__)
        return jsonify({"status": "error", "database": "unreachable"}), 503
