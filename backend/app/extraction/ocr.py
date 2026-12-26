"""Local OCR. Documents never leave the server in this step."""

import io
import os
import threading
from itertools import islice

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageOps, ImageSequence
from pillow_heif import register_heif_opener

from app.extraction.models import PageText, TextLine

STANDARD_SIZE = 1100
DETAILED_SIZE = 1800
MAX_PAGES = 40
PHOTO_FORMATS = ("JPEG", "PNG", "WEBP", "HEIF", "AVIF", "TIFF", "BMP", "GIF")

# Pillow refuses images above twice this size.
Image.MAX_IMAGE_PIXELS = 30_000_000
# The OCR engine enlarges narrow pages, which could use up all memory.
MAX_SHAPE = 5
# iPhones save photos as HEIC.
register_heif_opener()
_lock = threading.Lock()
_pdf_lock = threading.Lock()
_engine = None


class UnreadableFileError(ValueError):
    """The file is not a supported document."""


def _get_engine():
    global _engine
    with _lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR

            threads = int(os.getenv("OCR_THREADS", "2"))
            _engine = RapidOCR(intra_op_num_threads=threads, inter_op_num_threads=1)
        return _engine


def load_pages(content: bytes) -> list[Image.Image]:
    """Turn a PDF or photo into upright RGB page images."""
    try:
        if content[:1024].lstrip().startswith(b"%PDF"):
            # PDFium is not thread-safe, so pages are drawn one at a time.
            with _pdf_lock, pdfium.PdfDocument(content) as document:
                if len(document) > MAX_PAGES:
                    raise UnreadableFileError(f"More than {MAX_PAGES} pages")
                return [_render(page) for page in document]
        with Image.open(io.BytesIO(content), formats=PHOTO_FORMATS) as file:
            if file.format != "TIFF":
                # Phones store previews and depth maps as extra pictures. Only the first counts.
                return [_photo(file)]
            frames = islice(ImageSequence.Iterator(file), MAX_PAGES)
            return [_photo(frame.copy()) for frame in frames]
    except UnreadableFileError:
        raise
    except Exception as error:
        raise UnreadableFileError("File is not a readable PDF or image") from error


def _photo(image: Image.Image) -> Image.Image:
    ImageOps.exif_transpose(image, in_place=True)
    if image.has_transparency_data:
        # Transparent areas would turn black, so they are placed on white paper.
        image = image.convert("RGBA")
        image.thumbnail((DETAILED_SIZE, DETAILED_SIZE))
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
    image = image.convert("RGB")
    image.thumbnail((DETAILED_SIZE, DETAILED_SIZE))
    return _widen(image)


def _render(page: pdfium.PdfPage) -> Image.Image:
    scale = DETAILED_SIZE / max(page.get_size())
    return _widen(page.render(scale=scale).to_pil().convert("RGB"))


def _widen(image: Image.Image) -> Image.Image:
    """Put a very narrow page on wider white paper."""
    least = max(image.size) // MAX_SHAPE
    if min(image.size) >= least:
        return image
    paper = Image.new("RGB", (max(image.width, least), max(image.height, least)), "white")
    paper.paste(image, (0, 0))
    return paper


def to_jpeg(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=82)
    return buffer.getvalue()


def read_page(image: Image.Image, *, detailed: bool = False, rotation: int = 0) -> PageText:
    if rotation:
        image = image.rotate(rotation, expand=True)
    size = DETAILED_SIZE if detailed else STANDARD_SIZE
    page = image.copy()
    page.thumbnail((size, size))
    result, _ = _get_engine()(np.asarray(page)[:, :, ::-1], use_cls=False)
    width, height = page.size
    lines = []
    for corners, text, score in result or []:
        xs, ys = [p[0] / width for p in corners], [p[1] / height for p in corners]
        box = (min(xs), min(ys), max(xs), max(ys))
        lines.append(TextLine(text.strip(), box, round(float(score), 3)))
    return PageText(tuple(lines), width, height, rotation)
