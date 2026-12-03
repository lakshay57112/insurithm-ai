"""Read the text of a photo or a scanned PDF page with Tesseract OCR, in a separate process.

Same rules as pdf_text.py: uploaded files are untrusted, so the API never decodes one in its own
process. A child process with a time limit (and, where the OS allows it, a memory limit) decodes the
image and runs Tesseract, and only the text comes back. Nothing is stored and nothing leaves the server.

    image_kind(data)                          ->  "jpeg" | "png" | "heic" | "unsupported" | None
    await extract_image_text(data)            ->  OcrResult(text, confidence)
    await extract_scanned_pdf_page(data, i)   ->  OcrResult(text, confidence) for page i of a PDF

The child is this file run as ``python -m insurithm.image_text image|pdfpage ...``: bytes in on stdin,
one JSON object out on stdout.

Tesseract has to be installed (Linux: ``apt install tesseract-ocr``; Windows: the UB Mannheim installer).
If it isn't on PATH, set ``TESSERACT_CMD`` to the full path of tesseract.exe.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from .pdf_text import MEMORY_LIMIT_BYTES, _child_env

MAX_PIXELS_JPEG = 50_000_000  # JPEG can be decoded at a reduced size, so larger photos are fine
REDUCE_ABOVE = 24_000_000  # JPEGs bigger than this are decoded at half width and height
MAX_PIXELS_OTHER = 25_000_000  # PNG and HEIC are decoded at full size. An iPhone's "24 MP" photo is
# 24.47 million pixels and peaks at ~370 MB for the whole service; a 48 MP HEIC needs ~430 MB just to decode.
OCR_MAX_SIDE = 2500  # about 300 dpi for an A4 page that fills the photo; bigger only costs time and memory
PDF_DPI = 300
MIN_CONFIDENCE = 55.0  # mean word confidence (0-100); readable pages score ~90, unreadable ones ~0
MIN_CHARS = 20
TIMEOUT_SECONDS = 30.0  # per image or per scanned page (spec C2)
OCR_WAIT_SECONDS = 90.0  # how long a read waits for the one before it to finish
# One read at a time for the whole server: a 24 MP photo already peaks at ~370 MB of the free plan's 512 MB,
# so two at once could get the service killed. A thread lock, because reads run in worker threads.
_OCR_SLOT = threading.BoundedSemaphore(1)
BUSY = "The server is reading another photo right now. Try again in a minute."

_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"heif"}
_WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")

NOT_CLEAR = "We couldn't read this photo clearly. Take it again in good light, flat, with the whole page in the frame."
FORMATS = "Send the photo as a JPG, PNG or HEIC file."


@dataclass(frozen=True)
class OcrResult:
    text: str
    confidence: float  # mean word confidence, 0-100
    decoded_size: tuple[int, int]  # width and height after any reduction, before OCR


class OcrProblem(Exception):
    """The image cannot be used. `message` is written for the person who uploaded it."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def image_kind(data: bytes) -> str | None:
    """What kind of image the first bytes say this is. None means it isn't an image at all."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        return "heic"
    if data[4:8] == b"ftyp" or data.startswith((b"GIF87a", b"GIF89a", b"II*\x00", b"MM\x00*")) or (
        data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    ):
        return "unsupported"  # AVIF, GIF, TIFF, WebP
    return None


def tesseract_path() -> str | None:
    configured = os.environ.get("TESSERACT_CMD")
    if configured:
        return configured if Path(configured).is_file() else None
    found = shutil.which("tesseract")
    if found:
        return found
    return str(_WINDOWS_DEFAULT) if _WINDOWS_DEFAULT.is_file() else None


def _limits() -> list[str]:
    return [str(MAX_PIXELS_JPEG), str(REDUCE_ABOVE), str(MAX_PIXELS_OTHER), str(MIN_CONFIDENCE)]


def _kill_tree(proc: subprocess.Popen) -> None:
    """Stop the child and the Tesseract it started. Killing only the child would leave Tesseract running."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # the child leads its own process group (start_new_session)
        except (ProcessLookupError, PermissionError):
            pass
    proc.kill()


def _run_child(args: list[str], data: bytes, timeout: float) -> bytes:
    if not _OCR_SLOT.acquire(timeout=OCR_WAIT_SECONDS):
        raise OcrProblem("busy", BUSY)
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = _child_env()
        env["OMP_THREAD_LIMIT"] = "1"  # one thread: the free plan has a tenth of a CPU, and it saves memory
        proc = subprocess.Popen(
            [sys.executable, "-m", "insurithm.image_text", *args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, creationflags=flags,
            start_new_session=os.name != "nt",
        )
        try:
            out, _ = proc.communicate(data, timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            proc.communicate()
            raise OcrProblem("too_slow", "This image took too long to read. Try a smaller or clearer photo.") from None
        return out
    finally:
        _OCR_SLOT.release()


async def _ocr(args: list[str], data: bytes, timeout: float) -> OcrResult:
    tesseract = tesseract_path()
    if tesseract is None:
        raise OcrProblem("ocr_missing", "Reading photos isn't set up on this server yet. Paste the text of the letter instead.")
    out = await asyncio.to_thread(_run_child, [*args, tesseract, *_limits()], data, timeout)
    try:
        reply = json.loads(out.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise OcrProblem("unreadable", "This image could not be read. It may be damaged.") from None
    if not reply.get("ok"):
        raise OcrProblem(str(reply.get("code", "unreadable")), str(reply.get("message", "This image could not be read.")))
    return OcrResult(str(reply["text"]), float(reply["confidence"]), tuple(reply["decoded_size"]))


async def extract_image_text(data: bytes, *, timeout: float = TIMEOUT_SECONDS) -> OcrResult:
    return await _ocr(["image"], data, timeout)


async def extract_scanned_pdf_page(data: bytes, page_index: int, *, timeout: float = TIMEOUT_SECONDS) -> OcrResult:
    return await _ocr(["pdfpage", str(page_index)], data, timeout)


# ---- child process --------------------------------------------------------------------------------
def _reply(**fields: object) -> None:
    sys.stdout.write(json.dumps(fields))
    sys.stdout.flush()


def _tsv_to_text(tsv: str) -> tuple[str, float]:
    """Rebuild lines and paragraphs from Tesseract's TSV output; mean confidence of the words."""
    lines: list[str] = []
    confidences: list[float] = []
    last_line = last_par = None
    current: list[str] = []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) != 12 or cols[0] != "5":  # level 5 rows are words
            continue
        word, conf = cols[11].strip(), float(cols[10])
        if not word or conf < 0:
            continue
        par, line = (cols[2], cols[3]), (cols[2], cols[3], cols[4])
        if line != last_line and current:
            lines.append(" ".join(current))
            current = []
            if par != last_par:
                lines.append("")
        current.append(word)
        confidences.append(conf)
        last_line, last_par = line, par
    if current:
        lines.append(" ".join(current))
    mean = sum(confidences) / len(confidences) if confidences else 0.0
    return "\n".join(lines).strip(), mean


def _run_tesseract(image, tesseract: str, min_confidence: float) -> None:
    from PIL import ImageOps

    ImageOps.exif_transpose(image, in_place=True)  # phones store some photos sideways plus a "rotate me" tag
    image = image.convert("L")
    decoded = image.size
    if max(image.size) > OCR_MAX_SIDE:
        image.thumbnail((OCR_MAX_SIDE, OCR_MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    done = subprocess.run(
        [tesseract, "stdin", "stdout", "--psm", "4", "-l", "eng", "tsv"],
        input=buffer.getvalue(), capture_output=True, timeout=TIMEOUT_SECONDS - 2,
    )
    if done.returncode != 0:
        return _reply(ok=False, code="ocr_failed", message="This image could not be read. Try another photo, or paste the text.")
    text, confidence = _tsv_to_text(done.stdout.decode("utf-8", errors="replace"))
    if len(text) < MIN_CHARS or confidence < min_confidence:
        return _reply(ok=False, code="not_clear", message=NOT_CLEAR, confidence=round(confidence, 1))
    _reply(ok=True, text=text, confidence=round(confidence, 1), decoded_size=list(decoded))


def _image_child(tesseract: str, max_jpeg: int, reduce_above: int, max_other: int, min_confidence: float) -> None:
    from PIL import Image

    data = sys.stdin.buffer.read()
    kind = image_kind(data)
    if kind not in ("jpeg", "png", "heic"):
        return _reply(ok=False, code="unsupported_format", message=f"This kind of image can't be read here. {FORMATS}")
    if kind == "heic":
        import pillow_heif

        pillow_heif.register_heif_opener()
    Image.MAX_IMAGE_PIXELS = max(max_jpeg, max_other)  # Pillow's own bomb check as a second line
    image = Image.open(io.BytesIO(data))  # reads the header only; nothing is decoded yet
    width, height = image.size
    pixels = width * height
    limit = max_jpeg if kind == "jpeg" else max_other
    if pixels > limit:
        if kind == "heic":
            return _reply(ok=False, code="too_many_pixels",
                          message="This photo is too large to read here. Take it with the normal camera setting (not HEIF Max), or send it through WhatsApp.")
        return _reply(ok=False, code="too_many_pixels", message=f"This image is too large ({pixels // 1_000_000} megapixels). Send a smaller photo.")
    if kind == "jpeg" and pixels > reduce_above:
        image.draft("L", (width // 2, height // 2))  # decode at half size: a quarter of the memory
    image.load()
    _run_tesseract(image, tesseract, min_confidence)


def _pdf_page_child(page_index: int, tesseract: str, max_other: int, min_confidence: float) -> None:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(sys.stdin.buffer.read())
    page = document[page_index]
    width_pt, height_pt = page.get_size()
    scale = PDF_DPI / 72
    pixels = width_pt * height_pt * scale * scale
    if pixels > max_other:  # an oversized page: render it smaller rather than refuse it
        scale *= (max_other / pixels) ** 0.5
    image = page.render(scale=scale, grayscale=True).to_pil()
    _run_tesseract(image, tesseract, min_confidence)


def _child(argv: list[str]) -> None:
    try:
        import resource  # not available on Windows

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    except Exception:
        pass
    try:
        if argv[0] == "image":
            tesseract, max_jpeg, reduce_above, max_other, min_conf = argv[1:6]
            _image_child(tesseract, int(max_jpeg), int(reduce_above), int(max_other), float(min_conf))
        elif argv[0] == "pdfpage":
            page_index, tesseract, _max_jpeg, _reduce, max_other, min_conf = argv[1:7]
            _pdf_page_child(int(page_index), tesseract, int(max_other), float(min_conf))
        else:
            _reply(ok=False, code="bad_call", message="Unknown OCR request.")
    except subprocess.TimeoutExpired:
        _reply(ok=False, code="too_slow", message="This image took too long to read. Try a smaller or clearer photo.")
    except MemoryError:
        _reply(ok=False, code="too_big", message="This image is too large to read safely.")
    except Exception as err:  # Pillow's DecompressionBombError lands here too
        bomb = type(err).__name__ == "DecompressionBombError"
        _reply(ok=False, code="too_many_pixels" if bomb else "unreadable",
               message="This image is too large to read safely." if bomb else "This image could not be read. It may be damaged.")


if __name__ == "__main__":
    _child(sys.argv[1:])
