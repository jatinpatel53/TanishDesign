"""Files in a folder on this machine, for self-hosting (ADR-0003).

Works like the GCS signed-URL flow: the API hands the browser a short-lived link that is
signed with HMAC and binds the operation, the object key, and for uploads the exact content
type and size. The browser sends the bytes to /api/v1/blobs/<token>; nothing else can write.
Each object has a small sidecar file holding its content type and MD5."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.storage.blobstore import BlobInfo, UploadRequest

TOKEN_PATH = "/api/v1/blobs/"  # noqa: S105 - a URL path, not a secret
META = ".meta.json"


class BadToken(Exception):  # noqa: N818
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class LocalBlobStore:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._root = Path(settings.local_storage_dir).resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        key = settings.app_secret_key.get_secret_value().encode()
        self._sign_key = hmac.new(key, b"tsdc-local-blob-links", hashlib.sha256).digest()
        self._base = settings.public_app_url.rstrip("/")

    # --- signed links -------------------------------------------------------------------

    def _token(self, claims: dict[str, Any], minutes: int) -> str:
        claims = {**claims, "e": int(time.time()) + minutes * 60}
        body = _b64(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
        sig = _b64(hmac.new(self._sign_key, body.encode(), hashlib.sha256).digest())
        return f"{body}.{sig}"

    def read_token(self, token: str, op: str) -> dict[str, Any]:
        try:
            body, sig = token.split(".", 1)
            want = _b64(hmac.new(self._sign_key, body.encode(), hashlib.sha256).digest())
            if not hmac.compare_digest(sig, want):
                raise BadToken("signature")
            claims: dict[str, Any] = json.loads(_unb64(body))
        except (ValueError, json.JSONDecodeError) as e:
            raise BadToken("malformed") from e
        if claims.get("o") != op:
            raise BadToken("operation")
        if int(claims.get("e", 0)) < time.time():
            raise BadToken("expired")
        return claims

    def presign_upload(self, key: str, content_type: str, size: int) -> UploadRequest:
        t = self._token(
            {"o": "put", "k": key, "t": content_type, "s": size},
            self._settings.upload_url_ttl_minutes,
        )
        return UploadRequest(
            method="PUT", url=f"{self._base}{TOKEN_PATH}{t}", headers={"Content-Type": content_type}
        )

    def presign_download(self, key: str, filename: str, content_type: str) -> str:
        t = self._token(
            {"o": "get", "k": key, "t": content_type, "f": filename},
            self._settings.download_url_ttl_minutes,
        )
        return f"{self._base}{TOKEN_PATH}{t}"

    # --- objects ------------------------------------------------------------------------

    def path(self, key: str) -> Path:
        p = (self._root / key).resolve()
        if p == self._root or self._root not in p.parents or p.name.endswith(META):
            raise ValueError("object key outside the storage folder")
        return p

    def _meta(self, key: str) -> dict[str, Any] | None:
        m = self.path(key).with_name(self.path(key).name + META)
        try:
            return dict(json.loads(m.read_text()))
        except FileNotFoundError:
            return None

    def _put(self, key: str, data: bytes, content_type: str, *, overwrite: bool) -> None:
        p = self.path(key)
        if not overwrite and p.exists():
            raise FileExistsError(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        md5 = base64.b64encode(hashlib.md5(data).digest()).decode()  # noqa: S324 - integrity only
        meta = json.dumps({"content_type": content_type, "size": len(data), "md5": md5})
        for target, payload in ((p, data), (p.with_name(p.name + META), meta.encode())):
            fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".tmp-")
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, target)

    def receive_upload(self, key: str, data: bytes, content_type: str) -> None:
        self._put(key, data, content_type, overwrite=True)

    def stat(self, key: str) -> BlobInfo | None:
        meta = self._meta(key)
        if meta is None or not self.path(key).exists():
            return None
        return BlobInfo(
            size=self.path(key).stat().st_size,
            content_type=meta.get("content_type"),
            md5_base64=meta.get("md5"),
            crc32c_base64=None,
        )

    def read_head(self, key: str, length: int) -> bytes:
        with self.path(key).open("rb") as fh:
            return fh.read(length)

    def read_all(self, key: str) -> bytes:
        return self.path(key).read_bytes()

    def write(self, key: str, data: bytes, content_type: str) -> None:
        """Server-made files. Never overwrites an existing object."""
        self._put(key, data, content_type, overwrite=False)

    def delete(self, key: str) -> None:
        p = self.path(key)
        for f in (p, p.with_name(p.name + META)):
            f.unlink(missing_ok=True)
