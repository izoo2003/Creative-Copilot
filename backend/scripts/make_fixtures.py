"""Write the sample brand guide and campaign notes.

The guide is a text-layer PDF. It never mentions discounts, so the
abstention question has something real to refuse.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "fixtures"

# Whole words and the phrase. "sale" is matched as a word so it does not
# collide with an unrelated longer token we did not write.
FORBIDDEN = ("discount", "sale", "offer", "price", "promo", "coupon", "% off")

PAGES = (
    """Izoo2003 Brand Guide
Voice and tone

R1. Speak in a warm, honest, plain voice. Write the way a careful friend talks. Use short sentences. Name the tin, the wash, or the night balm, and stop there.

Do not invent a customer story. If a line is a first-person tale, it must be a real one we can show.

The brand is a small tin for daily skin care. Talk about how it feels in ordinary use: a quiet wash, a pocket tin, a night balm.""",
    """Izoo2003 Brand Guide
Headlines and hooks

R2. Do not shout. A hook is not a block of capital letters.
R3. Do not invent urgency. Do not write LAST CHANCE, only today, or act now.
R4. Do not claim the product is guaranteed, and do not call it #1 or the best.
R5. Use at most one emoji in a hook.
R6. Keep a hook under twelve words.

A hook names one true detail. It does not pile on claims.""",
    """Izoo2003 Brand Guide
Visual identity

Ink is #1B3A4B. Clay is #C4A484. Paper is #F4EFE6.
Use ink for words, clay for a single accent, and paper for the ground.

The logo needs clear space equal to the height of the wordmark on every side.
Headlines use a plain sans. Body text uses a readable serif.
Do not recolour the wordmark, and do not place it on a photograph.""",
    """Izoo2003 Brand Guide
Claims

R7. Do not make a health or medical claim. Do not say the balm cures, heals, or treats anything.
R8. A comparison needs proof you can show. Do not rank Izoo2003 against another brand without that proof.
R9. A paid post must say it is paid, in the same frame as the claim.

If a claim is not in this guide, do not add it.""",
    """Izoo2003 Brand Guide
Do and don't

Do: plain words, one idea, the real tin.
Don't: capital-letter shouting, fake urgency, a miracle claim, a pile of emoji, a medical promise, or a paid post with no disclosure.

When a line breaks R1 to R9, name the rule and rewrite the line.""",
)

NOTES = """Izoo2003 Travel Kit notes

The Travel Kit is for women aged 25 to 40 in Karachi who travel for work.
The first month aims for 12000 tins in homes.
These notes sit beside the brand guide. They do not add product claims.
"""


def main() -> int:
    problems = _forbidden(NOTES, "campaign notes")
    for index, page in enumerate(PAGES, start=1):
        problems.extend(_forbidden(page, f"page {index}"))
    if "R1" not in PAGES[0] or "#1B3A4B" not in PAGES[2]:
        problems.append("the guide is missing R1 or the ink colour")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    FIXTURES.mkdir(parents=True, exist_ok=True)
    _write_pdf(FIXTURES / "Brand_Guide.pdf")
    (FIXTURES / "campaign_notes.txt").write_text(NOTES, encoding="utf-8")
    print(f"wrote {FIXTURES / 'Brand_Guide.pdf'}")
    print(f"wrote {FIXTURES / 'campaign_notes.txt'}")
    return 0


def _write_pdf(path: Path) -> None:
    document = pymupdf.open()
    try:
        for page_text in PAGES:
            page = document.new_page(width=595, height=842)
            rect = pymupdf.Rect(64, 64, 531, 778)
            written = page.insert_textbox(rect, page_text, fontsize=12, fontname="helv")
            if written < 0:
                raise RuntimeError("a guide page does not fit on one sheet")
        document.save(path)
    finally:
        document.close()


def _forbidden(text: str, label: str) -> list[str]:
    folded = text.casefold()
    found = [word for word in FORBIDDEN if word.casefold() in folded]
    if not found:
        return []
    return [f"{label} contains: {', '.join(found)}"]


if __name__ == "__main__":
    raise SystemExit(main())
