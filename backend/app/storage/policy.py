"""What may be uploaded, by whom, and how big. Checked when the upload is requested and
again, against the stored object itself, when the upload is completed."""

import re
from collections.abc import Callable
from dataclasses import dataclass

MB = 1024 * 1024
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CATALOGUE_WRITERS = frozenset(
    {"owner", "admin", "catalogue_editor", "catalogue_approver", "engineer"}
)


def _is_pdf(head: bytes) -> bool:
    return head.startswith(b"%PDF-")


def _is_png(head: bytes) -> bool:
    return head.startswith(b"\x89PNG\r\n\x1a\n")


def _is_jpeg(head: bytes) -> bool:
    return head.startswith(b"\xff\xd8\xff")


def _is_webp(head: bytes) -> bool:
    return head[:4] == b"RIFF" and head[8:12] == b"WEBP"


def _is_zip(head: bytes) -> bool:
    return head.startswith(b"PK\x03\x04")


def _is_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        # The sample may end in the middle of a multi-byte character.
        return exc.start >= len(head) - 3
    return True


@dataclass(frozen=True)
class Policy:
    max_bytes: int
    types: dict[str, Callable[[bytes], bool]]  # content type -> signature check
    roles: frozenset[str]


POLICIES: dict[str, Policy] = {
    "datasheet": Policy(25 * MB, {"application/pdf": _is_pdf}, CATALOGUE_WRITERS),
    "product_image": Policy(
        10 * MB,
        {"image/png": _is_png, "image/jpeg": _is_jpeg, "image/webp": _is_webp},
        CATALOGUE_WRITERS,
    ),
    "branding_logo": Policy(
        2 * MB,
        {"image/png": _is_png, "image/jpeg": _is_jpeg},
        frozenset({"owner", "admin"}),
    ),
    # A drone photo or screenshot traced under a roof layout.
    "site_image": Policy(
        15 * MB,
        {"image/png": _is_png, "image/jpeg": _is_jpeg},
        frozenset({"owner", "admin", "sales", "engineer"}),
    ),
    "catalogue_import": Policy(
        20 * MB,
        {"text/csv": _is_text, XLSX: _is_zip},
        frozenset({"owner", "admin", "catalogue_editor"}),
    ),
}

HEAD_BYTES = 4096
_UNSAFE = re.compile(r"[\x00-\x1f\x7f/\\]")


def clean_filename(name: str) -> str:
    """Keep only the last path part, drop control characters, cap the length."""
    base = re.split(r"[/\\]", name)[-1]
    base = _UNSAFE.sub("_", base).strip().strip(".")
    return (base or "file")[:255]
