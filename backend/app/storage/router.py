"""Upload flow: request -> browser uploads straight to storage -> complete (verified) -> use.
Download: a short-lived URL, always as an attachment."""

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep, SettingsDep
from app.auth.sessions import now
from app.db.models import StoredFile
from app.storage.blobstore import BlobStore, get_blobstore
from app.storage.policy import HEAD_BYTES, POLICIES, clean_filename
from app.tenancy.context import TenantContext, TenantDep

router = APIRouter(prefix="/api/v1/organization/files", tags=["files"])
BlobStoreDep = Annotated[BlobStore, Depends(get_blobstore)]
Purpose = Literal["datasheet", "product_image", "catalogue_import", "branding_logo", "site_image"]


class UploadIn(StrictIn):
    purpose: Purpose
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=3, max_length=100)
    size_bytes: int = Field(gt=0)


class UploadRequestOut(BaseModel):
    method: str
    url: str
    headers: dict[str, str]
    expires_at: datetime


class FileOut(BaseModel):
    id: uuid.UUID
    purpose: str
    filename: str
    content_type: str
    size_bytes: int
    status: str
    rejection_reason: str | None
    created_at: datetime
    verified_at: datetime | None
    download_url: str | None = None


class UploadCreatedOut(BaseModel):
    file: FileOut
    upload: UploadRequestOut


def _out(f: StoredFile, download_url: str | None = None) -> FileOut:
    return FileOut(
        id=f.id,
        purpose=f.purpose,
        filename=f.original_filename,
        content_type=f.content_type,
        size_bytes=f.size_bytes,
        status=f.status,
        rejection_reason=f.rejection_reason,
        created_at=f.created_at,
        verified_at=f.verified_at,
        download_url=download_url,
    )


def _get(db: DbDep, tenant: TenantContext, file_id: uuid.UUID) -> StoredFile:
    f = db.scalar(
        select(StoredFile).where(
            StoredFile.id == file_id, StoredFile.organization_id == tenant.organization_id
        )
    )
    if f is None:
        raise AppError(404, "not_found", "File not found")
    return f


@router.post("", status_code=status.HTTP_201_CREATED)
def request_upload(
    body: UploadIn, tenant: TenantDep, db: DbDep, store: BlobStoreDep, settings: SettingsDep
) -> UploadCreatedOut:
    policy = POLICIES[body.purpose]
    if tenant.role not in policy.roles:
        raise AppError(403, "forbidden", "Your role does not allow uploading this kind of file")
    ctype = body.content_type.split(";")[0].strip().lower()
    if ctype not in policy.types:
        allowed = ", ".join(sorted(policy.types))
        raise AppError(422, "file_type_not_allowed", f"Allowed file types: {allowed}")
    if body.size_bytes > policy.max_bytes:
        mb = policy.max_bytes // (1024 * 1024)
        raise AppError(422, "file_too_large", f"Files of this kind can be at most {mb} MB")

    file_id = uuid.uuid4()
    # The key holds no user text, so a filename can never steer where an object lands.
    key = f"org/{tenant.organization_id}/{body.purpose}/{file_id}"
    f = StoredFile(
        id=file_id,
        organization_id=tenant.organization_id,
        purpose=body.purpose,
        object_key=key,
        original_filename=clean_filename(body.filename),
        content_type=ctype,
        size_bytes=body.size_bytes,
        created_by=tenant.user_id,
    )
    db.add(f)
    db.flush()
    upload = store.presign_upload(key, ctype, body.size_bytes)
    db.commit()
    return UploadCreatedOut(
        file=_out(f),
        upload=UploadRequestOut(
            method=upload.method,
            url=upload.url,
            headers=upload.headers,
            expires_at=f.created_at + timedelta(minutes=settings.upload_url_ttl_minutes),
        ),
    )


def _reject(db: DbDep, tenant: TenantContext, store: BlobStore, f: StoredFile, reason: str) -> None:
    store.delete(f.object_key)
    f.status = "rejected"
    f.rejection_reason = reason
    record(
        db,
        action="file.rejected",
        resource_type="file",
        resource_id=f.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"purpose": f.purpose, "reason": reason},
    )
    db.commit()
    raise AppError(422, "file_rejected", reason)


@router.post("/{file_id}/complete")
def complete_upload(
    file_id: uuid.UUID, tenant: TenantDep, db: DbDep, store: BlobStoreDep, settings: SettingsDep
) -> FileOut:
    f = _get(db, tenant, file_id)
    if f.status == "ready":
        return _out(f)  # idempotent: completing twice is fine
    if f.status == "rejected":
        raise AppError(422, "file_rejected", f.rejection_reason or "This upload was rejected")
    if f.status == "expired":
        raise AppError(422, "upload_expired", "This upload expired. Upload the file again.")
    if f.created_by != tenant.user_id:
        raise AppError(404, "not_found", "File not found")

    info = store.stat(f.object_key)
    if info is None:
        deadline = f.created_at + timedelta(minutes=settings.upload_url_ttl_minutes + 5)
        if now() > deadline:
            _reject(db, tenant, store, f, "The upload link expired before a file arrived")
        raise AppError(409, "upload_missing", "The file has not arrived in storage yet")
    if info.size != f.size_bytes:
        _reject(db, tenant, store, f, "The uploaded file size does not match")
    stored_type = (info.content_type or "").split(";")[0].strip().lower()
    if stored_type != f.content_type:
        _reject(db, tenant, store, f, "The uploaded file type does not match")
    check = POLICIES[f.purpose].types[f.content_type]
    if not check(store.read_head(f.object_key, HEAD_BYTES)):
        _reject(db, tenant, store, f, "The file content does not match its type")

    f.status = "ready"
    f.md5_base64 = info.md5_base64
    f.crc32c_base64 = info.crc32c_base64 or ""
    f.verified_at = now()
    record(
        db,
        action="file.uploaded",
        resource_type="file",
        resource_id=f.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={
            "purpose": f.purpose,
            "filename": f.original_filename,
            "size_bytes": f.size_bytes,
            "content_type": f.content_type,
        },
    )
    db.commit()
    return _out(f)


@router.get("/{file_id}")
def get_file(file_id: uuid.UUID, tenant: TenantDep, db: DbDep, store: BlobStoreDep) -> FileOut:
    f = _get(db, tenant, file_id)
    url = None
    if f.status == "ready":
        url = store.presign_download(f.object_key, f.original_filename, f.content_type)
    return _out(f, url)
