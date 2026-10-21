"""Plain-text extraction for uploaded model question papers (PDF / Word / text).

Deliberately free of any app/database imports so it stays a small, easily
testable helper -- app/services/paper_template.py builds on it.

PDF   -- PyMuPDF text layer, page by page. A scanned (image-only) PDF yields
         almost no text; the caller detects that with `looks_scanned()` and
         hands the raw PDF to Gemini instead, which can read page images.
DOCX  -- python-docx, walking the document body IN ORDER so paragraphs and
         tables keep their original sequence (exam patterns are very often
         laid out as tables: "Section | Questions | Marks | Time").
TXT   -- decoded as UTF-8 (falls back to latin-1).

DOC   -- legacy binary Word. There is no reliable pure-Python reader, so the
         upload is converted to .docx with LibreOffice (headless) by
         normalize_upload() BEFORE it is stored, and everything downstream
         only ever sees .docx. The server needs LibreOffice installed
         (Dockerfile: apt-get install -y libreoffice-writer; on Windows set
         SOFFICE_PATH if soffice.exe is not on PATH).
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Tuple

ALLOWED_EXTENSIONS = {".pdf": "pdf", ".docx": "docx", ".doc": "doc", ".txt": "txt"}

# Text longer than this is cut before being sent to Gemini / stored -- a
# model paper's structure is fully visible in far less.
MAX_TEXT_CHARS = 120_000

# Fewer real characters than this across the whole PDF => treat as scanned.
MIN_CHARS_FOR_TEXT_PDF = 200


class PaperTextError(Exception):
    """Raised with a message that is safe to show to the admin."""


def detect_file_type(filename: Optional[str]) -> str:
    ext = os.path.splitext((filename or "").lower())[1]
    file_type = ALLOWED_EXTENSIONS.get(ext)
    if not file_type:
        raise PaperTextError("Unsupported file type -- upload a PDF, Word (.doc / .docx) or text (.txt) file.")
    return file_type


def _find_soffice() -> Optional[str]:
    env = os.getenv("SOFFICE_PATH")
    if env and Path(env).exists():
        return env
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if Path(p).exists():
            return p
    return None


def convert_doc_to_docx(data: bytes) -> bytes:
    """Legacy .doc -> .docx via headless LibreOffice."""
    soffice = _find_soffice()
    if not soffice:
        raise PaperTextError(
            "This server can't read old .doc files yet (LibreOffice is not installed). "
            "Open the file in Word, use Save As -> Word Document (.docx) and upload that instead."
        )
    fail = "Couldn't convert this .doc file. Save it as .docx from Word and upload again."
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "upload.doc"
        src.write_bytes(data)
        try:
            # Own profile dir: parallel conversions / read-only $HOME don't clash.
            subprocess.run(
                [soffice, f"-env:UserInstallation={(Path(tmp) / 'profile').as_uri()}", "--headless",
                 "--convert-to", "docx", "--outdir", tmp, str(src)],
                check=True, capture_output=True, timeout=90,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise PaperTextError(fail) from exc
        out = Path(tmp) / "upload.docx"
        if not out.exists():
            raise PaperTextError(fail)
        return out.read_bytes()


def normalize_upload(data: bytes, file_type: str) -> Tuple[bytes, str]:
    """(bytes, type) to STORE: a .doc becomes a .docx, all else unchanged."""
    if file_type == "doc":
        return convert_doc_to_docx(data), "docx"
    return data, file_type


def _tidy(text: str) -> str:
    text = text.replace("\x00", "").replace("\xa0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pdf_text(data: bytes) -> str:
    try:
        import pymupdf
    except ImportError:  # older PyMuPDF releases
        import fitz as pymupdf  # type: ignore

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PaperTextError(f"Couldn't open this PDF ({exc}). Is it a valid, un-encrypted PDF?") from exc

    if getattr(doc, "needs_pass", False):
        raise PaperTextError("This PDF is password-protected -- remove the password and upload it again.")

    pages = []
    try:
        for i, page in enumerate(doc, start=1):
            pages.append(f"--- Page {i} ---\n{page.get_text('text', sort=True)}")
    finally:
        doc.close()
    return _tidy("\n\n".join(pages))


def extract_docx_text(data: bytes) -> str:
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        raise PaperTextError(
            "Reading Word files needs the 'python-docx' package on the server "
            "(pip install python-docx)."
        ) from exc

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise PaperTextError(f"Couldn't open this Word file ({exc}). Is it a valid .docx?") from exc

    lines = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = Paragraph(child, doc).text.strip()
            if text:
                lines.append(text)
        elif tag == "tbl":
            table = Table(child, doc)
            for row in table.rows:
                cells = []
                for cell in row.cells:
                    cell_text = " ".join(cell.text.split())
                    if not cells or cells[-1] != cell_text:  # merged cells repeat
                        cells.append(cell_text)
                if any(cells):
                    lines.append(" | ".join(cells))
    return _tidy("\n".join(lines))


def extract_txt(data: bytes) -> str:
    try:
        return _tidy(data.decode("utf-8"))
    except UnicodeDecodeError:
        return _tidy(data.decode("latin-1"))


def extract_text(data: bytes, file_type: str) -> str:
    if file_type == "pdf":
        text = extract_pdf_text(data)
    elif file_type == "docx":
        text = extract_docx_text(data)
    elif file_type == "txt":
        text = extract_txt(data)
    else:
        raise PaperTextError("Unsupported file type")
    return text[:MAX_TEXT_CHARS]


def looks_scanned(text: str, file_type: str) -> bool:
    """A PDF with (almost) no text layer is a scan -- OCR is needed."""
    if file_type != "pdf":
        return False
    # strip the "--- Page N ---" markers before counting
    body = re.sub(r"---\s*Page\s+\d+\s*---", "", text or "")
    return len(body.strip()) < MIN_CHARS_FOR_TEXT_PDF
