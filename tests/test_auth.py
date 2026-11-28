"""Authentication, session, and CSRF protection tests."""

from __future__ import annotations

from config import TestingConfig
from tests.conftest import api_post, auth_client, login_api


def test_invalid_credentials_rejected(client):
    resp = login_api(client, "creator1", "wrong-password")
    assert resp.status_code == 401
    assert "error" in resp.get_json()

    resp2 = login_api(client, "nonexistent", "anything")
    assert resp2.status_code == 401


def test_login_with_username_and_email(client):
    resp = login_api(client, "creator1@pepbrands.internal", TestingConfig.DEMO_CREATOR1_PASSWORD)
    assert resp.status_code == 200
    assert resp.get_json()["user"]["username"] == "creator1"

    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.get_json()["user"]["roles"] == ["Creator"]


def test_anonymous_protected_api_returns_401(client):
    assert client.get("/api/pos").status_code == 401
    assert client.get("/api/pos/1").status_code == 401
    assert client.get("/api/pos/1/pdf").status_code == 401
    assert client.get("/api/me").status_code == 401


def test_csrf_protection_blocks_missing_token(app):
    c = auth_client(app, "creator1")
    # Missing X-CSRFToken header on state-changing API request must fail with 400
    resp = c.post(
        "/api/pos",
        json={
            "po_number": "PO-CSRF-1",
            "po_date": "15-11-2026",
            "vendor_name": "Test Vendor",
            "document_total": "1000",
        },
    )
    assert resp.status_code == 400

    # Valid CSRF token succeeds
    ok = api_post(
        c,
        "/api/pos",
        {
            "po_number": "PO-CSRF-1",
            "po_date": "15-11-2026",
            "vendor_name": "Test Vendor",
            "document_total": "1000",
        },
    )
    assert ok.status_code == 201


def test_logout_invalidates_session(app):
    c = auth_client(app, "creator1")
    assert c.get("/api/me").status_code == 200
    out = api_post(c, "/api/logout")
    assert out.status_code == 200
    assert c.get("/api/me").status_code == 401


def test_production_rejects_default_insecure_secret_key():
    from app import create_app
    from config import Config

    class BadProdConfig(Config):
        IS_PRODUCTION = True
        TESTING = False
        SECRET_KEY = "dev-only-insecure-secret-change-me"

    try:
        create_app(BadProdConfig, auto_init_db=False)
        assert False, "Expected RuntimeError for insecure production SECRET_KEY"
    except RuntimeError:
        pass


def test_csrf_works_over_https_without_referer_when_token_valid(app):
    c = app.test_client()
    token = c.get("/api/csrf-token", headers={"X-Forwarded-Proto": "https"}).get_json()["csrf_token"]
    # Missing token over HTTPS still fails 400
    bad = c.post(
        "/api/login",
        json={"username": "creator1", "password": TestingConfig.DEMO_CREATOR1_PASSWORD},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert bad.status_code == 400
    # Valid X-CSRFToken over HTTPS without Referer succeeds
    ok = c.post(
        "/api/login",
        json={"username": "creator1", "password": TestingConfig.DEMO_CREATOR1_PASSWORD},
        headers={"X-Forwarded-Proto": "https", "X-CSRFToken": token},
    )
    assert ok.status_code == 200
    # Tampered/invalid X-CSRFToken over HTTPS is still rejected (400)
    tampered = c.post(
        "/api/pos",
        json={"po_number": "PO-TAMPER"},
        headers={"X-Forwarded-Proto": "https", "X-CSRFToken": "invalid-token-123"},
    )
    assert tampered.status_code == 400
