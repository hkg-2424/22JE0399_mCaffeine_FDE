"""Private object storage service for original PO PDFs (Supabase Storage + local test backend)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from flask import current_app


class StorageError(Exception):
    """Raised when object storage upload, download, or signed URL creation fails."""


def _cfg_get(config: Any, key: str, default: Any = None) -> Any:
    if isinstance(config, dict):
        return config.get(key, default)
    return getattr(config, key, default)


class StorageService:
    """Stores and retrieves original PO PDFs without exposing service credentials."""

    def __init__(self, config: Any) -> None:
        self.backend = str(_cfg_get(config, "STORAGE_BACKEND", "local")).lower()
        raw_sb_url = str(_cfg_get(config, "SUPABASE_URL", "")).strip().rstrip("/")
        parsed_sb = urlparse(raw_sb_url)
        self.supabase_url = (
            f"{parsed_sb.scheme}://{parsed_sb.netloc}"
            if parsed_sb.scheme and parsed_sb.netloc
            else raw_sb_url
        )
        self.service_key = str(_cfg_get(config, "SUPABASE_SERVICE_ROLE_KEY", ""))
        self.bucket = str(_cfg_get(config, "SUPABASE_STORAGE_BUCKET", "purchase-orders"))
        self.signed_ttl = int(_cfg_get(config, "SIGNED_URL_TTL_SECONDS", 300))
        self.local_dir = Path(_cfg_get(config, "LOCAL_STORAGE_DIR", "local_storage"))

    def generate_object_path(self) -> str:
        """Generate a safe, collision-free object path independent of user filenames."""
        now = datetime.now(timezone.utc)
        return f"po-pdfs/{now:%Y}/{now:%m}/{uuid.uuid4().hex}.pdf"

    def _supabase_headers(self, content_type: str | None = None) -> dict[str, str]:
        if not self.supabase_url or not self.service_key:
            raise StorageError("Supabase storage credentials are not configured.")
        headers = {
            "Authorization": f"Bearer {self.service_key}",
            "apikey": self.service_key,
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def upload_pdf(self, pdf_bytes: bytes, object_path: str) -> str:
        """Upload raw PDF bytes to the configured private storage backend."""
        if self.backend == "local":
            target = (self.local_dir / object_path).resolve()
            if not str(target).startswith(str(self.local_dir.resolve())):
                raise StorageError("Invalid storage path.")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(pdf_bytes)
            return object_path

        if self.backend != "supabase":
            raise StorageError(f"Unsupported storage backend: {self.backend}")

        url = f"{self.supabase_url}/storage/v1/object/{self.bucket}/{object_path}"
        headers = self._supabase_headers("application/pdf")
        headers["x-upsert"] = "false"
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(url, content=pdf_bytes, headers=headers)
            if resp.status_code not in (200, 201):
                current_app.logger.error(
                    "Supabase Storage upload failed: status=%s", resp.status_code
                )
                raise StorageError("Failed to store PDF in private object storage.")
            return object_path
        except httpx.HTTPError as exc:
            current_app.logger.error("Supabase Storage upload network error: %s", type(exc).__name__)
            raise StorageError("Could not reach private object storage.") from exc

    def delete_pdf(self, object_path: str) -> None:
        """Best-effort cleanup of an uploaded PDF when a subsequent DB write fails."""
        if not object_path:
            return
        if self.backend == "local":
            target = (self.local_dir / object_path).resolve()
            if target.exists() and str(target).startswith(str(self.local_dir.resolve())):
                target.unlink(missing_ok=True)
            return

        if self.backend != "supabase":
            return

        url = f"{self.supabase_url}/storage/v1/object/{self.bucket}/{object_path}"
        try:
            with httpx.Client(timeout=10.0) as client:
                client.delete(url, headers=self._supabase_headers())
        except Exception as exc:
            current_app.logger.warning(
                "Cleanup delete from storage failed for %s: %s", object_path, type(exc).__name__
            )

    def create_signed_url(self, object_path: str, expires_in: int | None = None) -> str:
        """Generate a short-lived signed URL for a private Supabase Storage object."""
        if self.backend != "supabase":
            raise StorageError("Signed URLs are only generated in Supabase storage mode.")
        ttl = expires_in or self.signed_ttl
        url = f"{self.supabase_url}/storage/v1/object/sign/{self.bucket}/{object_path}"
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(
                    url,
                    json={"expiresIn": ttl},
                    headers=self._supabase_headers("application/json"),
                )
            if resp.status_code != 200:
                current_app.logger.error(
                    "Supabase signed URL creation failed: status=%s", resp.status_code
                )
                raise StorageError("Failed to generate authorized PDF link.")
            data = resp.json()
            signed_rel = data.get("signedURL") or data.get("signedUrl")
            if not signed_rel:
                raise StorageError("Signed URL missing from storage response.")
            if signed_rel.startswith("http"):
                return signed_rel
            if not signed_rel.startswith("/"):
                signed_rel = "/" + signed_rel
            if not signed_rel.startswith("/storage/v1"):
                signed_rel = "/storage/v1" + signed_rel
            return f"{self.supabase_url}{signed_rel}"
        except httpx.HTTPError as exc:
            current_app.logger.error("Supabase signed URL network error: %s", type(exc).__name__)
            raise StorageError("Could not reach object storage for signed URL.") from exc

    def download_pdf_bytes(self, object_path: str) -> bytes:
        """Retrieve PDF bytes via local storage or a short-lived Supabase signed URL."""
        if self.backend == "local":
            target = (self.local_dir / object_path).resolve()
            if not target.exists() or not str(target).startswith(str(self.local_dir.resolve())):
                raise StorageError("Stored PDF object not found.")
            return target.read_bytes()

        signed_url = self.create_signed_url(object_path)
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.get(signed_url)
            if resp.status_code != 200:
                raise StorageError("Failed to retrieve PDF from private object storage.")
            return resp.content
        except httpx.HTTPError as exc:
            raise StorageError("Could not download PDF from object storage.") from exc
