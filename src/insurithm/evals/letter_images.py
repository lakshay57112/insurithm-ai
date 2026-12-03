"""Turn letter text into images that look like a scan or a phone photo, for OCR tests and the OCR eval.

    render_scan(text)            clean black-on-white A4 page at 150 dpi
    render_photo(text, seed)     the same page tilted, blurred, greyer and a little smaller
    to_bytes(image, "JPEG")      encode for upload (JPEG, PNG, HEIC, or PDF for an image-only PDF)

The font matters a lot for OCR: Pillow's built-in font is thin, and Tesseract reads it far worse than
the plain sans-serif fonts real letters use. So it uses DejaVu Sans (Linux; `apt install fonts-dejavu-core`)
or Arial (Windows), and falls back to the built-in font only when neither is installed. `FONT_NAME` says
which one was used, so eval numbers are only compared between runs with the same font.
"""

from __future__ import annotations

import io
import random
import textwrap

from PIL import Image, ImageDraw, ImageFilter, ImageFont

PAGE = (1240, 1754)  # A4 at 150 dpi
MARGIN = 90
LINE_HEIGHT = 32
WRAP = 84
FONT_SIZE = 22


def _font() -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, str]:
    for name in ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, FONT_SIZE), name.rsplit(".", 1)[0]
        except OSError:
            continue
    return ImageFont.load_default(size=FONT_SIZE), "Pillow built-in"


FONT, FONT_NAME = _font()


def render_scan(text: str) -> Image.Image:
    image = Image.new("L", PAGE, 255)
    draw = ImageDraw.Draw(image)
    y = MARGIN
    for paragraph in text.split("\n"):
        for line in textwrap.wrap(paragraph, WRAP) or [""]:
            draw.text((MARGIN, y), line, font=FONT, fill=0)
            y += LINE_HEIGHT
    return image


def render_photo(text: str, seed: int = 0) -> Image.Image:
    rng = random.Random(seed)
    image = render_scan(text)
    image = image.rotate(rng.uniform(-3, 3), expand=True, fillcolor=200).filter(ImageFilter.GaussianBlur(1.1))
    image = image.point(lambda p: int(p * 0.82 + 25))  # lower contrast, greyish paper
    return image.resize((int(image.width * 0.85), int(image.height * 0.85)))


def to_bytes(image: Image.Image, fmt: str = "JPEG", **options: object) -> bytes:
    buffer = io.BytesIO()
    fmt = fmt.upper()
    if fmt == "HEIC":
        import pillow_heif

        pillow_heif.register_heif_opener()
        fmt = "HEIF"  # pillow-heif's name for it; the file is a .heic like an iPhone's
    rgb = image.convert("RGB") if fmt in ("JPEG", "HEIF") else image
    rgb.save(buffer, fmt, **options)
    return buffer.getvalue()
