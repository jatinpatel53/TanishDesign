"""Signed upload and download links for the local file store (self-hosting, ADR-0003).

The token in the path is the only credential, as with a GCS signed URL. It expires within
minutes and binds the object key, and for uploads the exact content type and size."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response

from app.api.errors import AppError
from app.storage.blobstore import BlobStore, content_disposition, get_blobstore
from app.storage.localstore import BadToken, LocalBlobStore

router = APIRouter(prefix="/api/v1/blobs", tags=["files"])
StoreDep = Annotated[BlobStore, Depends(get_blobstore)]


def _local(store: BlobStore) -> LocalBlobStore:
    if not isinstance(store, LocalBlobStore):
        raise AppError(404, "not_found", "Not found")
    return store


def _claims(store: LocalBlobStore, token: str, op: str) -> dict[str, object]:
    try:
        return store.read_token(token, op)
    except BadToken as e:
        raise AppError(403, "link_invalid", "This file link is invalid or has expired") from e


@router.put("/{token}", status_code=200)
async def upload(token: str, request: Request, store: StoreDep) -> Response:
    local = _local(store)
    c = _claims(local, token, "put")
    size = int(str(c["s"]))
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) != size:
        raise AppError(422, "size_mismatch", "The file size does not match the upload request")
    if (request.headers.get("content-type") or "").split(";")[0].strip().lower() != c["t"]:
        raise AppError(422, "type_mismatch", "The file type does not match the upload request")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > size:
            raise AppError(422, "size_mismatch", "The file size does not match the upload request")
    if len(data) != size:
        raise AppError(422, "size_mismatch", "The file size does not match the upload request")
    local.receive_upload(str(c["k"]), bytes(data), str(c["t"]))
    return Response(status_code=200)


@router.get("/{token}")
def download(token: str, store: StoreDep) -> FileResponse:
    local = _local(store)
    c = _claims(local, token, "get")
    path = local.path(str(c["k"]))
    if not path.is_file():
        raise AppError(404, "not_found", "File not found")
    return FileResponse(
        path,
        media_type=str(c["t"]),
        headers={
            "Content-Disposition": content_disposition(str(c["f"])),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
