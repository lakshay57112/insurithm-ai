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


# --------------------------------------------------------------------------- one read at a time, and no leftover Tesseract
import io  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

posix_only = pytest.mark.skipif(os.name == "nt", reason="uses a stand-in Tesseract shell script")


def tiny_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("L", (200, 80), 255).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def slow_tesseract(tmp_path, monkeypatch):
    """A stand-in for Tesseract that logs when it starts and ends, then sleeps."""
    log = tmp_path / "runs.log"

    def make(seconds: float):
        script = tmp_path / "tesseract"
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys, time\n"
            "sys.stdin.buffer.read()\n"
            f"log = open({str(log)!r}, 'a')\n"
            "log.write(json.dumps(['start', os.getpid(), time.time()]) + '\\n'); log.flush()\n"
            f"time.sleep({seconds})\n"
            "log.write(json.dumps(['end', os.getpid(), time.time()]) + '\\n'); log.flush()\n",
            encoding="utf-8",
        )
        script.chmod(0o755)
        monkeypatch.setenv("TESSERACT_CMD", str(script))
        return log

    return make


def runs(log) -> dict[int, dict[str, float]]:
    found: dict[int, dict[str, float]] = {}
    for line in log.read_text(encoding="utf-8").splitlines():
        what, pid, at = json.loads(line)
        found.setdefault(pid, {})[what] = at
    return found


@posix_only
def test_photos_are_read_one_at_a_time(slow_tesseract):
    """Two big photos at once could pass the free plan's 512 MB, so reads queue instead of overlapping."""
    log = slow_tesseract(1.0)

    async def two_at_once():
        return await asyncio.gather(extract_image_text(tiny_png()), extract_image_text(tiny_png()), return_exceptions=True)

    asyncio.run(two_at_once())
    first, second = sorted(runs(log).values(), key=lambda r: r["start"])
    assert first["end"] <= second["start"]


@posix_only
def test_a_read_that_times_out_leaves_no_tesseract_running(slow_tesseract):
    log = slow_tesseract(30)
    with pytest.raises(OcrProblem) as caught:
        asyncio.run(extract_image_text(tiny_png(), timeout=3))
    assert caught.value.code == "too_slow"
    (pid,) = runs(log)
    time.sleep(0.5)
    if running(pid):
        os.kill(pid, 9)
        pytest.fail("Tesseract was still running after the read timed out")


def running(pid: int) -> bool:
    """A killed process nobody has collected yet (a zombie) is not running."""
    from pathlib import Path

    status = Path(f"/proc/{pid}/status")
    if status.exists():
        return "\tZ" not in next(line for line in status.read_text().splitlines() if line.startswith("State"))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_read_waits_only_so_long_for_another_one_to_finish(tmp_path, monkeypatch):
    fake = tmp_path / "tesseract"
    fake.write_text("", encoding="utf-8")
    monkeypatch.setenv("TESSERACT_CMD", str(fake))
    monkeypatch.setattr(image_text, "OCR_WAIT_SECONDS", 0.2)
    holding = threading.Event()
    release = threading.Event()

    def busy():
        with image_text._OCR_SLOT:
            holding.set()
            release.wait(5)

    other = threading.Thread(target=busy)
    other.start()
    holding.wait(5)
    try:
        with pytest.raises(OcrProblem) as caught:
            read(tiny_png())
    finally:
        release.set()
        other.join()
    assert caught.value.code == "busy" and "Try again in a minute" in caught.value.message
