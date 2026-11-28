"""Shared pytest fixtures, CSRF-aware client helpers, and synthetic PDF generators."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf
import pytest

from app import create_app
from config import TestingConfig
from database.seed import seed_demo_users
from models import db


@pytest.fixture()
def app(tmp_path: Path):
    db_path = tmp_path / "test.db"
    storage_dir = tmp_path / "storage"

    class LocalTestConfig(TestingConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path.as_posix()}"
        LOCAL_STORAGE_DIR = str(storage_dir)

    application = create_app(LocalTestConfig, auto_init_db=True)
    with application.app_context():
        seed_demo_users(LocalTestConfig, reset_passwords=True)
    yield application
    with application.app_context():
        if db.session is not None:
            db.session.remove()
        if db.engine is not None:
            db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


def get_csrf_token(client) -> str:
    resp = client.get("/api/csrf-token")
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def login_api(client, username: str, password: str):
    token = get_csrf_token(client)
    return client.post(
        "/api/login",
        json={"username": username, "password": password},
        headers={"X-CSRFToken": token},
    )


def auth_client(app, username: str):
    passwords = {
        "creator1": TestingConfig.DEMO_CREATOR1_PASSWORD,
        "creator2": TestingConfig.DEMO_CREATOR2_PASSWORD,
        "approver1": TestingConfig.DEMO_APPROVER1_PASSWORD,
        "lead1": TestingConfig.DEMO_LEAD1_PASSWORD,
        "admin1": TestingConfig.DEMO_ADMIN1_PASSWORD,
    }
    c = app.test_client()
    resp = login_api(c, username, passwords[username])
    assert resp.status_code == 200, resp.get_json()
    return c


def api_post(client, path: str, json_data: dict[str, Any] | None = None):
    token = get_csrf_token(client)
    return client.post(path, json=json_data or {}, headers={"X-CSRFToken": token})


def api_patch(client, path: str, json_data: dict[str, Any]):
    token = get_csrf_token(client)
    return client.patch(path, json=json_data, headers={"X-CSRFToken": token})


def api_delete(client, path: str, json_data: dict[str, Any] | None = None):
    token = get_csrf_token(client)
    return client.delete(path, json=json_data or {}, headers={"X-CSRFToken": token})


def api_upload(client, path: str, pdf_bytes: bytes, filename: str = "po.pdf"):
    import io

    token = get_csrf_token(client)
    return client.post(
        path,
        data={"file": (io.BytesIO(pdf_bytes), filename)},
        content_type="multipart/form-data",
        headers={"X-CSRFToken": token},
    )


def make_synthetic_po_pdf(
    *,
    po_label: str = "Order No.",
    po_number: str = "PO-2026-901",
    date_label: str = "Order Date",
    po_date_str: str = "24/11/2026",
    vendor_label: str = "Supplier",
    vendor_name: str = "Botanical Extracts Pvt Ltd",
    total_label: str = "Grand Total",
    total_str: str = "Rs. 75,000.00",
    boxed_header: bool = False,
    include_sr_col: bool = True,
    line_items: list[tuple[str, str, str, str, str]] | None = None,
) -> bytes:
    """Generate an independent digital PO PDF with configurable layout and labels."""
    if line_items is None:
        line_items = [
            ("SKU-101", "Cold Pressed Caffeine Oil\nGrade A 5L Can", "10", "Rs. 4,500.00", "Rs. 45,000.00"),
            ("SKU-202", "Niacinamide USP Powder", "15", "Rs. 2,000.00", "Rs. 30,000.00"),
        ]

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((210, 50), "PEP BRANDS - PURCHASE ORDER", fontsize=14)

    if boxed_header:
        page.insert_text((50, 90), po_label, fontsize=9)
        page.insert_text((50, 106), po_number, fontsize=11)
        page.insert_text((260, 90), date_label, fontsize=9)
        page.insert_text((260, 106), po_date_str, fontsize=11)
        page.insert_text((50, 132), vendor_label, fontsize=9)
        page.insert_text((50, 148), vendor_name, fontsize=11)
        y = 190
    else:
        page.insert_text((50, 95), f"{po_label} : {po_number}", fontsize=10)
        page.insert_text((390, 95), f"{date_label} : {po_date_str}", fontsize=10)
        page.insert_text((50, 118), f"{vendor_label} : {vendor_name}", fontsize=10)
        y = 165

    if include_sr_col:
        page.insert_text((45, y), "Sr.", fontsize=9)
        page.insert_text((80, y), "Item Code", fontsize=9)
        page.insert_text((155, y), "Item Description", fontsize=9)
        page.insert_text((350, y), "Qty", fontsize=9)
        page.insert_text((415, y), "Rate (Rs.)", fontsize=9)
        page.insert_text((500, y), "Amount (Rs.)", fontsize=9)
    else:
        page.insert_text((50, y), "SKU", fontsize=9)
        page.insert_text((125, y), "Description", fontsize=9)
        page.insert_text((350, y), "Qty", fontsize=9)
        page.insert_text((415, y), "Unit Price", fontsize=9)
        page.insert_text((500, y), "Amount", fontsize=9)

    y += 24
    for idx, (sku, desc, qty, rate, amt) in enumerate(line_items, start=1):
        lines = desc.split("\n")
        if include_sr_col:
            page.insert_text((45, y), str(idx), fontsize=9)
            page.insert_text((80, y), sku, fontsize=9)
            page.insert_text((155, y), lines[0], fontsize=9)
        else:
            page.insert_text((50, y), sku, fontsize=9)
            page.insert_text((125, y), lines[0], fontsize=9)
        page.insert_text((350, y), qty, fontsize=9)
        page.insert_text((415, y), rate, fontsize=9)
        page.insert_text((500, y), amt, fontsize=9)
        for extra in lines[1:]:
            y += 14
            page.insert_text((155 if include_sr_col else 125, y), extra, fontsize=9)
        y += 22

    y += 18
    page.insert_text((340, y), f"{total_label} :", fontsize=11)
    page.insert_text((485, y), total_str, fontsize=11)

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes
