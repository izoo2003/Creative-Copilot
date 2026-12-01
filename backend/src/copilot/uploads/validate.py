"""Decide whether an uploaded file can be queued."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_PDF_MAGIC = b"%PDF"
_MB = 1024 * 1024
_KINDS = {
    ".pdf": ("pdf", "application/pdf"),
    ".txt": ("text", "text/plain"),
    ".md": ("text", "text/markdown"),
}


class UploadRejected(Exception):
    """The file never reaches the database."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class AcceptedUpload:
    filename: str
    kind: str
    mime: str
    content: bytes


def validate_upload(filename: str | None, content: bytes, *, max_bytes: int) -> AcceptedUpload:
    """Accept a PDF or text file, or raise UploadRejected with an HTTP status."""
    name = _filename(filename)
    kind_and_mime = _KINDS.get(Path(name).suffix.lower())
    if kind_and_mime is None:
        raise _unsupported()
    if len(content) == 0:
        raise UploadRejected(400, "empty_file", "Choose a file that is not empty.")
    if len(content) > max_bytes:
        raise UploadRejected(413, "too_large", _size_message(max_bytes))

    kind, mime = kind_and_mime
    if kind == "pdf":
        if not content.startswith(_PDF_MAGIC):
            raise _unsupported()
    elif b"\x00" in content or content.startswith(_PDF_MAGIC):
        raise _unsupported()
    return AcceptedUpload(filename=name, kind=kind, mime=mime, content=content)


def clean_conversation_id(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > 200:
        raise UploadRejected(400, "bad_conversation", "The conversation id is too long.")
    return text


def _filename(filename: str | None) -> str:
    if filename is None or not str(filename).strip():
        raise UploadRejected(400, "empty_file", "Choose a file that is not empty.")
    name = Path(str(filename).replace("\\", "/")).name
    if not name or name in {".", ".."}:
        raise UploadRejected(400, "empty_file", "Choose a file that is not empty.")
    return name


def _unsupported() -> UploadRejected:
    return UploadRejected(415, "unsupported_type", "Upload a PDF or a text file.")


def _size_message(max_bytes: int) -> str:
    if max_bytes % _MB == 0:
        return f"This file is larger than {max_bytes // _MB} MB."
    return f"This file is larger than {max_bytes} bytes."
