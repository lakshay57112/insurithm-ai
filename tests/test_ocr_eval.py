"""The OCR eval: letter facts read back from rendered scans and photos must stay above a floor."""

import asyncio

import pytest

from insurithm.evals import ocr_eval
from insurithm.evals.letter_images import FONT_NAME
from insurithm.image_text import tesseract_path


@pytest.mark.skipif(tesseract_path() is None, reason="Tesseract is not installed")
@pytest.mark.skipif(FONT_NAME != "DejaVuSans", reason="floors were measured with DejaVu Sans (apt install fonts-dejavu-core)")
def test_facts_survive_ocr_above_the_floor(tmp_path):
    report = asyncio.run(ocr_eval.evaluate(ocr_eval.load_cases(), photo_dir=tmp_path))
    scans, photos = report["summary"]["scan"], report["summary"]["photo"]
    # Measured 30 Nov 2026 with Tesseract 5.3.4: scans 15/15, photos 12/15. Floors sit just below.
    assert scans["total"] == photos["total"] == 15
    assert scans["matched"] >= 14, report["rows"]
    assert photos["matched"] >= 11, report["rows"]


def test_real_photos_are_grouped_by_case_and_page(tmp_path):
    for name in ("C01.jpg", "C02-2.heic", "C02-1.HEIC", "notes.txt", "C03-1.png"):
        (tmp_path / name).write_bytes(b"")
    found = ocr_eval.real_photos(tmp_path)
    assert {case: [p.name for p in paths] for case, paths in found.items()} == {
        "C01": ["C01.jpg"], "C02": ["C02-1.HEIC", "C02-2.heic"], "C03": ["C03-1.png"],
    }
    assert ocr_eval.real_photos(tmp_path / "missing") == {}
