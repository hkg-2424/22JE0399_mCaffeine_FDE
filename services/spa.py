"""Helper for serving the compiled Vite + React SPA from Flask."""

from __future__ import annotations

from pathlib import Path

from flask import Response, current_app, request
from flask_wtf.csrf import generate_csrf

FRONTEND_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def should_serve_react_spa() -> bool:
    """Return True when React SPA serving is enabled and dist/index.html is built."""
    if request.args.get("legacy") == "1":
        return False
    if not current_app.config.get("SERVE_REACT_SPA", True):
        return False
    return (FRONTEND_DIST_DIR / "index.html").is_file()


def render_react_spa() -> Response:
    """Serve frontend/dist/index.html with a fresh CSRF meta tag and no-store caching."""
    html = (FRONTEND_DIST_DIR / "index.html").read_text(encoding="utf-8")
    csrf_meta = f'<meta name="csrf-token" content="{generate_csrf()}" />'
    if "</head>" in html:
        html = html.replace("</head>", f"  {csrf_meta}\n  </head>", 1)
    return Response(
        html,
        mimetype="text/html",
        headers={"Cache-Control": "no-store"},
    )
