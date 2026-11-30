"""OCR of photos and scanned PDF pages (insurithm.image_text). Needs Tesseract; skipped without it."""

import asyncio

import pytest
from PIL import Image, ImageFilter

from insurithm import image_text
from insurithm.evals.letter_images import render_photo, render_scan, to_bytes
from insurithm.facts import extract_facts
from insurithm.image_text import OcrProblem, extract_image_text, extract_scanned_pdf_page, image_kind

LETTER = (
    "Dear Policyholder,\n"
    "Claim No: CLM-2026-01101   Policy No: HP-778812\n"
    "Date: 12 September 2026\n"
    "Your claim of Rs. 1,25,000 has been settled at Rs. 70,000 under clause 2.1 of the policy.\n"
    "You may appeal within 30 days of this letter."
)

needs_tesseract = pytest.mark.skipif(image_text.tesseract_path() is None, reason="Tesseract is not installed")


def facts(text: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for fact in extract_facts(text).facts:
        found.setdefault(fact.kind, set()).add(fact.value)
    return found


def read(data: bytes):
    return asyncio.run(extract_image_text(data))


def problem(data: bytes) -> OcrProblem:
    with pytest.raises(OcrProblem) as caught:
        read(data)
    return caught.value


# ---- format detection: no Tesseract needed ---------------------------------------------------------
def test_image_kind_comes_from_the_first_bytes_not_the_name():
    assert image_kind(to_bytes(render_scan("x"), "JPEG")) == "jpeg"
    assert image_kind(to_bytes(render_scan("x"), "PNG")) == "png"
    assert image_kind(to_bytes(render_scan("x"), "HEIC")) == "heic"
    assert image_kind(to_bytes(render_scan("x"), "GIF")) == "unsupported"
    assert image_kind(to_bytes(render_scan("x"), "WEBP")) == "unsupported"
    assert image_kind(b"%PDF-1.7 ...") is None
    assert image_kind(LETTER.encode()) is None


def test_without_tesseract_the_message_says_to_paste_the_text(monkeypatch):
    monkeypatch.setattr(image_text, "tesseract_path", lambda: None)
    caught = problem(to_bytes(render_scan(LETTER)))
    assert caught.code == "ocr_missing" and "Paste the text" in caught.message


# ---- reading --------------------------------------------------------------------------------------
@needs_tesseract
@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "HEIC"])
def test_a_photo_is_read_with_every_fact_intact(fmt):
    result = read(to_bytes(render_photo(LETTER, seed=3), fmt))
    assert facts(result.text) == facts(LETTER)
    assert result.confidence > 80


@needs_tesseract
def test_a_sideways_photo_with_a_rotate_tag_is_turned_upright():
    sideways = render_scan(LETTER).rotate(90, expand=True)  # stored on its side, like many phone photos
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 degrees clockwise to display
    result = read(to_bytes(sideways, "JPEG", exif=exif.tobytes()))
    assert facts(result.text) == facts(LETTER)


@needs_tesseract
def test_a_scanned_pdf_page_is_read():
    pdf = to_bytes(render_scan(LETTER), "PDF", resolution=150)
    result = asyncio.run(extract_scanned_pdf_page(pdf, 0))
    assert facts(result.text) == facts(LETTER)


# ---- refusing, with a plain reason ----------------------------------------------------------------
@needs_tesseract
def test_a_blurry_photo_is_refused_instead_of_guessed():
    caught = problem(to_bytes(render_photo(LETTER).filter(ImageFilter.GaussianBlur(6))))
    assert caught.code == "not_clear" and "good light" in caught.message


@needs_tesseract
def test_a_blank_page_is_refused():
    assert problem(to_bytes(Image.new("L", (1240, 1754), 255))).code == "not_clear"


@needs_tesseract
def test_other_image_formats_and_broken_files_are_refused():
    assert problem(to_bytes(render_scan(LETTER), "GIF")).code == "unsupported_format"
    broken = problem(b"\xff\xd8\xff\xe0" + b"\x00" * 500)
    assert broken.code == "unreadable" and "damaged" in broken.message


@needs_tesseract
def test_pixel_limits_are_checked_before_decoding(monkeypatch):
    monkeypatch.setattr(image_text, "MAX_PIXELS_OTHER", 1_000_000)
    heic = problem(to_bytes(render_scan(LETTER), "HEIC"))  # 2.2 MP
    assert heic.code == "too_many_pixels" and "normal camera setting" in heic.message
    png = problem(to_bytes(render_scan(LETTER), "PNG"))
    assert png.code == "too_many_pixels" and "megapixels" in png.message
    monkeypatch.setattr(image_text, "MAX_PIXELS_JPEG", 1_000_000)
    assert problem(to_bytes(render_scan(LETTER), "JPEG")).code == "too_many_pixels"


@needs_tesseract
def test_a_big_jpeg_is_decoded_at_half_size(monkeypatch):
    monkeypatch.setattr(image_text, "REDUCE_ABOVE", 1_000_000)
    big = render_scan(LETTER).resize((2480, 3508))  # 8.7 MP, over the lowered threshold
    result = read(to_bytes(big, "JPEG"))
    assert result.decoded_size == (1240, 1754)
    assert facts(result.text) == facts(LETTER)


@needs_tesseract
def test_a_slow_read_is_stopped():
    with pytest.raises(OcrProblem) as caught:
        asyncio.run(extract_image_text(to_bytes(render_photo(LETTER)), timeout=0.01))
    assert caught.value.code == "too_slow"


def test_tsv_is_rebuilt_into_lines_and_paragraphs():
    header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
    rows = [
        "5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t96\tDear", "5\t1\t1\t1\t1\t2\t0\t0\t1\t1\t94\tSir,",
        "4\t1\t1\t1\t2\t0\t0\t0\t1\t1\t-1\t", "5\t1\t1\t1\t2\t1\t0\t0\t1\t1\t90\tLine",
        "5\t1\t1\t2\t1\t1\t0\t0\t1\t1\t80\tNext",
    ]
    text, confidence = image_text._tsv_to_text("\n".join([header, *rows]))
    assert text == "Dear Sir,\nLine\n\nNext"
    assert confidence == pytest.approx((96 + 94 + 90 + 80) / 4)


def test_a_normal_24_mp_iphone_photo_is_within_the_pixel_limit():
    # iPhone 15 and later save "24 MP" photos at 4284 x 5712, which is 24.47 million pixels.
    assert image_text.MAX_PIXELS_OTHER >= 4284 * 5712
