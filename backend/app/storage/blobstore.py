"""BlobStore adapter: Google Cloud Storage in hosted environments, fake-gcs-server locally.

Hosted uploads use V4 signed PUT URLs that bind the content type and the exact size
(`x-goog-content-length-range`), so GCS itself rejects anything else. Signing uses the
runtime service account through the IAM signBlob API; no key files exist anywhere."""

from dataclasses import dataclass, field
from datetime import timedelta
from functools import lru_cache
from typing import Any, Protocol
from urllib.parse import quote

from app.core.config import Settings, get_settings


@dataclass(frozen=True)
class UploadRequest:
    """What the browser must send: method, URL and these exact headers, body = file bytes."""

    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class BlobInfo:
    size: int
    content_type: str | None
    md5_base64: str | None
    crc32c_base64: str | None


class BlobStore(Protocol):
    def presign_upload(self, key: str, content_type: str, size: int) -> UploadRequest: ...

    def presign_download(self, key: str, filename: str, content_type: str) -> str: ...

    def stat(self, key: str) -> BlobInfo | None: ...

    def read_head(self, key: str, length: int) -> bytes: ...

    def read_all(self, key: str) -> bytes: ...

    def write(self, key: str, data: bytes, content_type: str) -> None: ...

    def delete(self, key: str) -> None: ...


def content_disposition(filename: str) -> str:
    """attachment; with an ASCII fallback and an RFC 5987 UTF-8 name. Never inline."""
    ascii_name = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\;' else "_" for c in filename
    )
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


class GcsBlobStore:
    def __init__(self, settings: Settings, client: Any = None) -> None:
        from google.cloud import storage

        self._settings = settings
        self._client = client or storage.Client(project=settings.gcp_project_id)
        self._bucket = self._client.bucket(settings.gcs_bucket_files)

    def _signing_kwargs(self) -> dict[str, Any]:
        """Key-less signing on Cloud Run: pass the service account email and an access token
        so the library calls IAM signBlob instead of needing a private key."""
        import google.auth.transport.requests

        creds = self._client._credentials  # noqa: SLF001 - the library exposes no public accessor
        if getattr(creds, "signer", None) is not None:
            return {"credentials": creds}
        if not creds.valid:
            creds.refresh(google.auth.transport.requests.Request())
        return {"service_account_email": creds.service_account_email, "access_token": creds.token}

    def presign_upload(self, key: str, content_type: str, size: int) -> UploadRequest:
        headers = {"Content-Type": content_type, "x-goog-content-length-range": f"{size},{size}"}
        url = self._bucket.blob(key).generate_signed_url(
            version="v4",
            method="PUT",
            expiration=timedelta(minutes=self._settings.upload_url_ttl_minutes),
            content_type=content_type,
            headers={"x-goog-content-length-range": headers["x-goog-content-length-range"]},
            **self._signing_kwargs(),
        )
        return UploadRequest(method="PUT", url=url, headers=headers)

    def presign_download(self, key: str, filename: str, content_type: str) -> str:
        return str(
            self._bucket.blob(key).generate_signed_url(
                version="v4",
                method="GET",
                expiration=timedelta(minutes=self._settings.download_url_ttl_minutes),
                response_disposition=content_disposition(filename),
                response_type=content_type,
                **self._signing_kwargs(),
            )
        )

    def stat(self, key: str) -> BlobInfo | None:
        blob = self._bucket.get_blob(key)
        if blob is None:
            return None
        return BlobInfo(
            size=int(blob.size or 0),
            content_type=blob.content_type,
            md5_base64=blob.md5_hash,
            crc32c_base64=blob.crc32c,
        )

    def read_head(self, key: str, length: int) -> bytes:
        return bytes(self._bucket.blob(key).download_as_bytes(start=0, end=max(length - 1, 0)))

    def read_all(self, key: str) -> bytes:
        """Whole object. Callers only use this for files whose size the API already verified."""
        return bytes(self._bucket.blob(key).download_as_bytes())

    def write(self, key: str, data: bytes, content_type: str) -> None:
        """Server-made files (generated documents). Never overwrites an existing object."""
        self._bucket.blob(key).upload_from_string(
            data, content_type=content_type, if_generation_match=0
        )

    def delete(self, key: str) -> None:
        from google.api_core.exceptions import NotFound

        try:
            self._bucket.blob(key).delete()
        except NotFound:
            pass


class EmulatorBlobStore(GcsBlobStore):
    """fake-gcs-server for local work and tests. It does not check signatures, so URLs are
    plain emulator URLs; size and type are verified by the API after upload instead."""

    def __init__(self, settings: Settings) -> None:
        from google.api_core.client_options import ClientOptions
        from google.auth.credentials import AnonymousCredentials
        from google.cloud import storage

        assert settings.gcs_emulator_host  # noqa: S101 - chosen by make_blobstore only when set
        self._internal = settings.gcs_emulator_host.rstrip("/")
        self._public = (settings.gcs_emulator_public_url or self._internal).rstrip("/")
        client = storage.Client(
            project=settings.gcp_project_id,
            credentials=AnonymousCredentials(),  # type: ignore[no-untyped-call]
            client_options=ClientOptions(api_endpoint=self._internal),
        )
        super().__init__(settings, client)
        if not self._bucket.exists():
            self._client.create_bucket(settings.gcs_bucket_files)

    def presign_upload(self, key: str, content_type: str, size: int) -> UploadRequest:
        b = quote(self._settings.gcs_bucket_files, safe="")
        url = (
            f"{self._public}/upload/storage/v1/b/{b}/o?uploadType=media&name={quote(key, safe='')}"
        )
        return UploadRequest(method="POST", url=url, headers={"Content-Type": content_type})

    def presign_download(self, key: str, filename: str, content_type: str) -> str:
        b = quote(self._settings.gcs_bucket_files, safe="")
        return f"{self._public}/download/storage/v1/b/{b}/o/{quote(key, safe='')}?alt=media"


@lru_cache
def get_blobstore() -> BlobStore:
    settings = get_settings()
    if settings.storage_backend == "local":
        from app.storage.localstore import LocalBlobStore

        return LocalBlobStore(settings)
    if settings.gcs_emulator_host:
        return EmulatorBlobStore(settings)
    return GcsBlobStore(settings)
