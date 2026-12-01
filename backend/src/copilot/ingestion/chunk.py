"""Pack pages into chunks without cutting a numbered or bulleted rule."""

from __future__ import annotations

import re
from dataclasses import dataclass

from copilot.ingestion.parse import Page

_CHARS_PER_TOKEN = 4
_HEADING = re.compile(r"^#{1,6}\s+(\S.*?)\s*$")
_RULE = re.compile(r"^(?:\d+[.)]\s+\S|[-*•]\s+\S)")


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    page_start: int
    page_end: int
    section_title: str | None


@dataclass(frozen=True)
class _Block:
    text: str
    page: int
    section_title: str | None
    kind: str


def token_count(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + _CHARS_PER_TOKEN - 1) // _CHARS_PER_TOKEN)


def chunk_pages(
    pages: list[Page],
    *,
    target_tokens: int,
    overlap_tokens: int,
) -> list[Chunk]:
    """Pack blocks up to the target. A rule stays in one chunk even when it is longer."""
    if target_tokens < 1:
        raise ValueError("target_tokens must be at least 1")
    if overlap_tokens < 0:
        raise ValueError("overlap_tokens must be zero or more")

    blocks: list[_Block] = []
    for page in pages:
        blocks.extend(_page_blocks(page))
    pieces = _split_long_paragraphs(blocks, target_tokens)
    grouped = _pack(pieces, target_tokens, overlap_tokens)
    chunks: list[Chunk] = []
    for group in grouped:
        text = "\n\n".join(block.text for block in group if block.text.strip())
        if not text:
            continue
        pages_used = [block.page for block in group]
        section = next((block.section_title for block in group if block.section_title), None)
        chunks.append(
            Chunk(
                index=len(chunks),
                text=text,
                page_start=min(pages_used),
                page_end=max(pages_used),
                section_title=section,
            )
        )
    return chunks


def _page_blocks(page: Page) -> list[_Block]:
    section: str | None = None
    blocks: list[_Block] = []
    paragraph: list[str] = []
    rule: list[str] | None = None

    def flush_paragraph() -> None:
        nonlocal paragraph
        text = "\n".join(paragraph).strip()
        paragraph = []
        if text:
            blocks.append(_Block(text, page.number, section, "paragraph"))

    def flush_rule() -> None:
        nonlocal rule
        if not rule:
            return
        blocks.append(_Block("\n".join(rule).strip(), page.number, section, "rule"))
        rule = None

    for raw in page.text.splitlines():
        if not raw.strip():
            flush_rule()
            flush_paragraph()
            continue
        if rule is not None and (raw.startswith(" ") or raw.startswith("\t")):
            rule.append(raw.strip())
            continue
        flush_rule()
        heading = _HEADING.match(raw.strip())
        if heading:
            flush_paragraph()
            section = heading.group(1).strip()
            blocks.append(_Block(section, page.number, section, "heading"))
            continue
        if _RULE.match(raw.strip()) and not paragraph:
            rule = [raw.strip()]
            continue
        paragraph.append(raw.strip())
    flush_rule()
    flush_paragraph()
    return blocks


def _split_long_paragraphs(blocks: list[_Block], target_tokens: int) -> list[_Block]:
    pieces: list[_Block] = []
    for block in blocks:
        if block.kind != "paragraph" or token_count(block.text) <= target_tokens:
            pieces.append(block)
            continue
        current: list[str] = []
        current_tokens = 0
        for word in block.text.split():
            cost = token_count(word)
            if current and current_tokens + cost > target_tokens:
                pieces.append(
                    _Block(" ".join(current), block.page, block.section_title, "paragraph")
                )
                current = []
                current_tokens = 0
            current.append(word)
            current_tokens += cost
        if current:
            pieces.append(_Block(" ".join(current), block.page, block.section_title, "paragraph"))
    return pieces


def _pack(blocks: list[_Block], target_tokens: int, overlap_tokens: int) -> list[list[_Block]]:
    groups: list[list[_Block]] = []
    current: list[_Block] = []
    current_tokens = 0
    added = 0

    def close(keep_overlap: bool) -> None:
        nonlocal current, current_tokens, added
        if added == 0:
            current = []
            current_tokens = 0
            return
        groups.append(list(current))
        tail = _overlap_tail(current, overlap_tokens) if keep_overlap else []
        current = list(tail)
        current_tokens = sum(token_count(block.text) for block in current)
        added = 0

    for block in blocks:
        cost = token_count(block.text)
        if block.kind == "heading" and added:
            close(False)
        elif block.kind == "heading":
            current = []
            current_tokens = 0
        elif current and current_tokens + cost > target_tokens:
            close(True)
            if current and block.kind == "rule" and current_tokens + cost > target_tokens:
                current = []
                current_tokens = 0
        current.append(block)
        current_tokens += cost
        added += 1
    close(False)
    return groups


def _overlap_tail(blocks: list[_Block], overlap_tokens: int) -> list[_Block]:
    if overlap_tokens <= 0 or not blocks:
        return []
    last = blocks[-1]
    if last.kind == "heading" or token_count(last.text) > overlap_tokens:
        return []
    return [last]
