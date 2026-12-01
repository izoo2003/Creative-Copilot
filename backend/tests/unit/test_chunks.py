"""Chunks keep a numbered rule whole and remember its page and heading."""

import pymupdf
import pytest

from copilot.ingestion.chunk import chunk_pages
from copilot.ingestion.parse import DocumentReadError, Page, parse_document


def test_numbered_rule_stays_in_one_chunk() -> None:
    rule = "1. " + ("never shout " * 40)
    rule = rule.strip()
    pages = [Page(number=2, text=f"# Voice\n\n{rule}")]

    chunks = chunk_pages(pages, target_tokens=5, overlap_tokens=0)
    owners = [chunk for chunk in chunks if rule in chunk.text]

    assert len(owners) == 1
    assert owners[0].text.count(rule) == 1
    assert owners[0].page_start == 2
    assert owners[0].page_end == 2
    assert owners[0].section_title == "Voice"


def test_blank_pdf_has_no_text_layer() -> None:
    with pytest.raises(DocumentReadError, match="no text layer"):
        parse_document("pdf", _pdf(None))


def test_one_page_pdf_returns_its_text() -> None:
    parsed = parse_document("pdf", _pdf("Hello from the guide"))

    assert parsed.page_count == 1
    assert parsed.pages[0].number == 1
    assert "Hello from the guide" in parsed.pages[0].text


def _pdf(text: str | None) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    if text:
        page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content
