"""Unit tests for Supabase private object storage client and cleanup behavior."""

from __future__ import annotations

from types import SimpleNamespace

import httpx

from services.storage import StorageError, StorageService


def test_supabase_storage_upload_sign_and_delete(app, monkeypatch):
    calls: list[tuple[str, str]] = []

    class FakeResponse:
        def __init__(self, status_code: int, json_data=None, content: bytes = b""):
            self.status_code = status_code
            self._json = json_data or {}
            self.content = content

        def json(self):
            return self._json

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            calls.append(("POST", url))
            if "/object/sign/" in url:
                return FakeResponse(200, {"signedURL": "/object/sign/purchase-orders/test.pdf?token=abc"})
            return FakeResponse(200, {"Key": "purchase-orders/test.pdf"})

        def delete(self, url, **kwargs):
            calls.append(("DELETE", url))
            return FakeResponse(200)

    monkeypatch.setattr(httpx, "Client", FakeClient)

    cfg = SimpleNamespace(
        STORAGE_BACKEND="supabase",
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="secret-role-key",
        SUPABASE_STORAGE_BUCKET="purchase-orders",
        SIGNED_URL_TTL_SECONDS=300,
        LOCAL_STORAGE_DIR="unused",
    )
    with app.app_context():
        svc = StorageService(cfg)
        path = svc.generate_object_path()
        assert path.startswith("po-pdfs/") and path.endswith(".pdf")
        assert svc.upload_pdf(b"%PDF-1.4\n", path) == path
        signed = svc.create_signed_url(path)
        assert signed == "https://example.supabase.co/storage/v1/object/sign/purchase-orders/test.pdf?token=abc"
        svc.delete_pdf(path)

    assert len(calls) == 3
    assert calls[0][0] == "POST"
    assert "/storage/v1/object/purchase-orders/" in calls[0][1]
    assert calls[1][0] == "POST"
    assert "/storage/v1/object/sign/purchase-orders/" in calls[1][1]
    assert calls[2][0] == "DELETE"


def test_supabase_storage_missing_credentials_raises(app):
    cfg = SimpleNamespace(
        STORAGE_BACKEND="supabase",
        SUPABASE_URL="",
        SUPABASE_SERVICE_ROLE_KEY="",
        SUPABASE_STORAGE_BUCKET="purchase-orders",
        SIGNED_URL_TTL_SECONDS=300,
        LOCAL_STORAGE_DIR="unused",
    )
    with app.app_context():
        svc = StorageService(cfg)
        try:
            svc.upload_pdf(b"%PDF-1.4\n", "po-pdfs/a.pdf")
            assert False, "Expected StorageError"
        except StorageError:
            pass


def test_storage_service_reads_flask_config_dict(app):
    app.config["STORAGE_BACKEND"] = "supabase"
    app.config["SUPABASE_URL"] = "https://proj.supabase.co"
    app.config["SUPABASE_SERVICE_ROLE_KEY"] = "key-123"
    app.config["SUPABASE_STORAGE_BUCKET"] = "purchase-orders"
    app.config["SIGNED_URL_TTL_SECONDS"] = 180

    svc = StorageService(app.config)
    assert svc.backend == "supabase"
    assert svc.supabase_url == "https://proj.supabase.co"
    assert svc.service_key == "key-123"
    assert svc.bucket == "purchase-orders"
    assert svc.signed_ttl == 180


def test_storage_service_normalizes_rest_path_from_supabase_url(app):
    from config import normalize_supabase_url

    assert normalize_supabase_url("https://proj.supabase.co/rest/v1/") == "https://proj.supabase.co"
    app.config["SUPABASE_URL"] = "https://proj.supabase.co/rest/v1"
    svc = StorageService(app.config)
    assert svc.supabase_url == "https://proj.supabase.co"
