"""Text extraction from PDF (with OCR fallback) and DOCX files.

`extract(path, file_type, cfg)` returns an `Extraction` with a list of
(page, text) segments. `page` is the 1-based PDF page number, or None for
DOCX (Word files do not store page numbers; pagination happens when rendered).
"""
import logging
import os
import re
import shutil
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

DEFAULT_WINDOWS_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


class ExtractionError(Exception):
    """Raised with a user-facing message when a document cannot be read."""


@dataclass
class Extraction:
    segments: list  # list[(page: int | None, text: str)]
    page_count: int | None = None
    warnings: list = field(default_factory=list)


def _clean(text):
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


# --------------------------------------------------------------------------- OCR
def resolve_tesseract(cfg):
    """Return (path, None) if Tesseract is usable, else (None, reason)."""
    import pytesseract

    configured = cfg.get("TESSERACT_CMD") or ""
    if configured:
        if not os.path.isfile(configured):
            return None, f"TESSERACT_CMD is set to '{configured}', but that file does not exist."
        candidate = configured
    else:
        candidate = shutil.which("tesseract")
        if not candidate and os.path.isfile(DEFAULT_WINDOWS_TESSERACT):
            candidate = DEFAULT_WINDOWS_TESSERACT
        if not candidate:
            return None, (
                "Tesseract OCR is not installed or not on PATH. Install it (see README) "
                "or set TESSERACT_CMD in .env to the full path of tesseract.exe."
            )
    pytesseract.pytesseract.tesseract_cmd = candidate
    try:
        pytesseract.get_tesseract_version()
    except Exception as exc:  # noqa: BLE001 - any failure means OCR is unusable
        return None, f"Tesseract at '{candidate}' could not be run: {exc}"
    return candidate, None


def _ocr_page(page, cfg):
    import pytesseract
    from PIL import Image

    pix = page.get_pixmap(dpi=cfg["OCR_DPI"], alpha=False)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return pytesseract.image_to_string(image, lang=cfg["OCR_LANG"])


# --------------------------------------------------------------------------- PDF
def _extract_pdf(path, cfg):
    import pymupdf

    try:
        doc = pymupdf.open(path)
    except Exception as exc:  # noqa: BLE001 - detail is logged, not shown (it contains server paths)
        log.warning("Could not open PDF %s: %s", path, exc)
        raise ExtractionError("The PDF could not be opened. It may be corrupt or not a real PDF.") from exc

    with doc:
        if doc.needs_pass:
            raise ExtractionError("The PDF is password-protected. Remove the password and upload it again.")
        if doc.page_count == 0:
            raise ExtractionError("The PDF has no pages.")

        segments, warnings = [], []
        needs_ocr = []
        for index in range(doc.page_count):
            try:
                text = _clean(doc.load_page(index).get_text("text"))
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Page {index + 1} could not be read: {exc}")
                continue
            if len(text) >= cfg["OCR_MIN_CHARS"]:
                segments.append((index + 1, text))
            else:
                needs_ocr.append((index, text))

        if needs_ocr:
            tesseract, reason = resolve_tesseract(cfg)
            if tesseract is None:
                # Keep whatever little embedded text those pages had.
                segments.extend((i + 1, t) for i, t in needs_ocr if t)
                if not segments:
                    raise ExtractionError(
                        "This PDF has no extractable text (it looks scanned) and OCR is unavailable. "
                        + reason
                    )
                warnings.append(
                    f"{len(needs_ocr)} page(s) had little or no embedded text and were not OCR'd. {reason}"
                )
            else:
                failed = 0
                for index, embedded in needs_ocr:
                    try:
                        text = _clean(_ocr_page(doc.load_page(index), cfg))
                    except Exception:  # noqa: BLE001
                        failed += 1
                        text = ""
                    best = text if len(text) > len(embedded) else embedded
                    if best:
                        segments.append((index + 1, best))
                if failed:
                    warnings.append(f"OCR failed on {failed} page(s).")
                segments.sort(key=lambda s: s[0])

        if not segments:
            raise ExtractionError("No text could be extracted from this PDF (all pages are empty).")
        return Extraction(segments=segments, page_count=doc.page_count, warnings=warnings)


# --------------------------------------------------------------------------- DOCX
def _extract_docx(path):
    import docx
    from docx.table import Table

    try:
        document = docx.Document(path)
    except Exception as exc:  # noqa: BLE001 - detail is logged, not shown (it contains server paths)
        log.warning("Could not open DOCX %s: %s", path, exc)
        raise ExtractionError("The DOCX file could not be opened. It may be corrupt or not a real Word document.") from exc

    parts = []
    for block in document.iter_inner_content():  # paragraphs and tables in document order
        if isinstance(block, Table):
            for row in block.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(dict.fromkeys(cells)))  # merged cells repeat; dedupe
        else:
            if block.text.strip():
                parts.append(block.text)

    text = _clean("\n".join(parts))
    if not text:
        raise ExtractionError("The DOCX file contains no text.")
    return Extraction(segments=[(None, text)], page_count=None)


def extract(path, file_type, cfg):
    if file_type == "pdf":
        return _extract_pdf(path, cfg)
    if file_type == "docx":
        return _extract_docx(path)
    raise ExtractionError(f"Unsupported file type: {file_type}")
