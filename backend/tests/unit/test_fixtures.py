"""The sample files stay silent on discounts and keep the rules we cite."""

from pathlib import Path

import pymupdf

REPO_ROOT = Path(__file__).resolve().parents[3]
GUIDE = REPO_ROOT / "fixtures" / "Brand_Guide.pdf"
NOTES = REPO_ROOT / "fixtures" / "campaign_notes.txt"
FORBIDDEN = ("discount", "sale", "offer", "price", "promo", "coupon", "% off")


def test_brand_guide_has_rules_and_no_discount_language() -> None:
    assert GUIDE.is_file()
    document = pymupdf.open(GUIDE)
    try:
        assert document.page_count == 5
        text = "\n".join(page.get_text() for page in document)
    finally:
        document.close()
    folded = text.casefold()
    found = [word for word in FORBIDDEN if word.casefold() in folded]
    assert found == []
    assert "R1" in text
    assert "#1B3A4B" in text
    assert "R9" in text


def test_campaign_notes_name_the_travel_kit_audience() -> None:
    text = NOTES.read_text(encoding="utf-8")
    folded = text.casefold()
    found = [word for word in FORBIDDEN if word.casefold() in folded]
    assert found == []
    assert "12000" in text
    assert "Karachi" in text
