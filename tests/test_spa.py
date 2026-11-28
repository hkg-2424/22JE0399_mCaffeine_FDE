"""Tests for serving the compiled Vite + React SPA from Flask and API re-extraction."""

from __future__ import annotations

import re
from pathlib import Path

from config import TestingConfig
from database.seed import seed_demo_users
from models import db
from tests.conftest import api_post, api_upload, auth_client, make_synthetic_po_pdf


def test_flask_serves_react_spa_and_assets_with_csrf(tmp_path: Path):
    from app import create_app

    dist_index = Path(__file__).resolve().parent.parent / "frontend" / "dist" / "index.html"
    if not dist_index.is_file():
        return

    class SpaTestConfig(TestingConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{(tmp_path / 'spa.db').as_posix()}"
        LOCAL_STORAGE_DIR = str(tmp_path / "storage")
        SERVE_REACT_SPA = True

    app = create_app(SpaTestConfig, auto_init_db=True)
    with app.app_context():
        seed_demo_users(SpaTestConfig, reset_passwords=True)

    c = app.test_client()
    r = c.get("/login")
    assert r.status_code == 200
    assert b'<div id="root"></div>' in r.data
    assert b'<meta name="csrf-token"' in r.data

    # Extract asset paths from index.html and confirm Flask serves them
    assets = re.findall(rb'"(/assets/[^"]+)"', r.data)
    assert len(assets) >= 1
    for asset_path in assets:
        ar = c.get(asset_path.decode("utf-8"))
        assert ar.status_code == 200

    # Protected APIs still enforce 401 even when SPA mode is enabled
    assert c.get("/api/pos").status_code == 401

    with app.app_context():
        if db.session is not None:
            db.session.remove()
        if db.engine is not None:
            db.engine.dispose()


def test_api_reextract_from_stored_pdf(app):
    c1 = auth_client(app, "creator1")
    c2 = auth_client(app, "creator2")

    pdf_bytes = make_synthetic_po_pdf(po_number="PO-2026-888", total_str="Rs. 75,000.00")
    up = api_upload(c1, "/api/pos/upload", pdf_bytes, "reextract.pdf")
    assert up.status_code == 201
    po_id = up.get_json()["id"]

    # Corrupt draft values manually, then re-extract from stored PDF
    from tests.conftest import api_patch

    api_patch(
        c1,
        f"/api/pos/{po_id}",
        {
            "po_number": "PO-2026-888",
            "po_date": "24-11-2026",
            "vendor_name": "Wrong Vendor",
            "document_total": "100.00",
            "line_items": [],
        },
    )

    re_c2 = api_post(c2, f"/api/pos/{po_id}/reextract")
    assert re_c2.status_code == 404

    re_ok = api_post(c1, f"/api/pos/{po_id}/reextract")
    assert re_ok.status_code == 200
    body = re_ok.get_json()
    assert body["vendor_name"] == "Botanical Extracts Pvt Ltd"
    assert body["document_total_paise"] == 7500000
    assert len(body["line_items"]) == 2
