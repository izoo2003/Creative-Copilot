"""Read a PDF or text file into pages."""

from __future__ import annotations

from dataclasses import dataclass


class DocumentReadError(Exception):
    """The file cannot be read. The message is safe to show on the screen."""


@dataclass(frozen=True)
class Page:
    number: int
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    pages: list[Page]
    page_count: int


def parse_document(kind: str, content: bytes) -> ParsedDocument:
    if kind == "pdf":
        return _parse_pdf(content)
    return _parse_text(content)


def _parse_pdf(content: bytes) -> ParsedDocument:
    import pymupdf

    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise DocumentReadError("This PDF could not be read.") from exc

    pages: list[Page] = []
    try:
        for number, page in enumerate(document, start=1):
            text = page.get_text("text").strip()
            if text:
                pages.append(Page(number=number, text=text))
        page_count = document.page_count
    finally:
        document.close()

    if not pages:
        raise DocumentReadError("This PDF has no text layer.")
    return ParsedDocument(pages=pages, page_count=page_count)


def _parse_text(content: bytes) -> ParsedDocument:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    stripped = text.strip()
    if not stripped:
        raise DocumentReadError("This file has no text.")
    return ParsedDocument(pages=[Page(number=1, text=stripped)], page_count=1)
