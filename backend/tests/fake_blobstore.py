"""In-memory BlobStore for tests. `put` plays the browser's direct upload."""

import base64
import hashlib

from app.storage.blobstore import BlobInfo, UploadRequest


class MemoryBlobStore:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    def write(self, key: str, data: bytes, content_type: str) -> None:
        assert key not in self.objects, "objects are never overwritten"
        self.objects[key] = (data, content_type)

    def presign_upload(self, key: str, content_type: str, size: int) -> UploadRequest:
        return UploadRequest(
            "PUT",
            f"memory://upload/{key}",
            {"Content-Type": content_type, "x-goog-content-length-range": f"{size},{size}"},
        )

    def presign_download(self, key: str, filename: str, content_type: str) -> str:
        return f"memory://download/{key}?filename={filename}"

    def stat(self, key: str) -> BlobInfo | None:
        if key not in self.objects:
            return None
        data, ctype = self.objects[key]
        md5 = base64.b64encode(hashlib.md5(data).digest()).decode()  # noqa: S324 - mirrors GCS
        return BlobInfo(size=len(data), content_type=ctype, md5_base64=md5, crc32c_base64="crc")

    def read_head(self, key: str, length: int) -> bytes:
        return self.objects[key][0][:length]

    def read_all(self, key: str) -> bytes:
        return self.objects[key][0]

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)
