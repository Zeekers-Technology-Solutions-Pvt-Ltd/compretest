"""Fetch + text-extraction for previous-year exam papers
(app/models/paper_source.py -- ExamPaperSource).

Two independent steps, both orchestrated by fetch_and_extract() below:

    fetch_pdf(url)      -- downloads a *public* PDF (a normal HTTP GET, the
                            same request a browser would make -- no auth
                            bypass, no private/undocumented API calls) with
                            a size cap and a real "this is actually a PDF"
                            check, and saves it to local disk.
    extract_pdf_text()  -- pulls the text layer out of the saved PDF,
                            page by page, and flags which pages look like
                            they have little/no real text (i.e. are
                            probably scanned images that need OCR -- OCR
                            itself is a follow-up slice, not implemented
                            here; those pages are just flagged for now so
                            the admin/parser knows to treat them as
                            low-confidence rather than silently getting
                            nothing) OR look like they extracted *something*
                            but it's likely garbled (a broken/embedded math
                            font decoding to replacement characters or
                            Private-Use-Area codepoints instead of real
                            text -- a common failure mode for equation-heavy
                            PDFs that a simple character-count check alone
                            would miss entirely, since a garbled page can
                            still have plenty of characters).

Storage convention mirrors app/services/evidence_service.py: a local,
day-partitioned directory under an env-configured root, uuid filenames.
Swap this for blob storage (S3/GCS/etc.) later without touching the
caller -- fetch_and_extract() only cares about the paths it gets back.

Column-aware extraction: many competitive-exam papers (JEE Advanced, JEE
Main, GATE, CUET) are typeset in two side-by-side columns. PyMuPDF's
plain page.get_text("text") extracts in the PDF's own internal block
order, which for a genuine two-column layout frequently interleaves the
two columns' lines instead of reading column 1 top-to-bottom then column
2 top-to-bottom -- passing sort=True alone doesn't fix this either (it
sorts primarily by vertical position, which still interleaves two
full-height columns row by row). _detect_two_column_layout() /
_column_sorted_text() below give each page's text blocks an explicit
column-then-row order when (and only when) a page actually looks
two-column -- see _detect_two_column_layout()'s docstring for exactly how
conservative that check is, since a wrongly-triggered re-sort on a
genuinely single-column page would scramble otherwise-correct text.
"""
import logging
import os
import re
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from fastapi.concurrency import run_in_threadpool

from app.models.paper_source import ExamPaperSource
from app.models.quiz import now_ist

logger = logging.getLogger(__name__)

# A real question paper PDF is rarely more than a few MB of text+images;
# 40MB is generous headroom while still refusing to stream something
# absurd (a misidentified video file, an infinite redirect target, etc.)
# into memory/disk unbounded.
MAX_PDF_BYTES = 40 * 1024 * 1024

# A page with fewer real characters than this is treated as "probably a
# scanned image, not a text layer" -- e.g. a page that's just a diagram,
# or a paper that was scanned+flattened rather than exported from a
# text-based source. Deliberately conservative (low threshold) since a
# false "needs OCR" flag just costs an admin a glance, but a false
# "this page is fine" on a genuinely blank/garbled extraction silently
# loses questions.
MIN_CHARS_FOR_TEXT_PAGE = 40

# A page whose extracted text is more than this fraction Unicode
# replacement characters (U+FFFD -- "couldn't decode this byte/glyph") or
# Private-Use-Area codepoints (U+E000-U+F8FF -- the classic signature of a
# PDF embedding a custom/subset math or symbol font with no usable
# ToUnicode CMap, so PyMuPDF falls back to the font's raw internal glyph
# IDs instead of real characters) is treated as "likely garbled", not just
# "has some odd characters" -- equation-heavy pages are exactly where this
# happens, and exactly where silently trusting a mis-decoded '=' or '√'
# would be worst. Deliberately checked independently of
# MIN_CHARS_FOR_TEXT_PAGE: a garbled page can still have plenty of
# characters (just wrong ones), so the char-count check alone would never
# catch it.
GARBLED_TEXT_RATIO_THRESHOLD = 0.02

_PUA_RE = re.compile("[\uE000-\uF8FF]")

# Matches the "--- Page N ---" markers _extract_pdf_text_sync() writes
# between every page's content in the saved extracted-text file -- used
# by page_infos_from_extracted_text() below to recover per-page info from
# that file without re-opening the PDF. (app/services/paper_parser.py has
# its own copy of this pattern for chunking; deliberately not shared, so
# neither module has to import the other just for a regex -- this module
# is the one that *writes* the format.)
_EXTRACTED_PAGE_MARKER_RE = re.compile(r"---\s*Page\s+(\d+)\s*---")

# How far past a page's exact horizontal midline a text block may extend
# and still count as "confined to one column" for _detect_two_column_layout
# -- a small slack (not zero) since real column edges are rarely pixel-
# perfectly aligned to the page's geometric center.
_COLUMN_GUTTER_FRACTION = 0.04


def _garbled_ratio(text: str) -> float:
    """Fraction of `text`'s characters that are Unicode replacement
    characters or Private-Use-Area codepoints -- see
    GARBLED_TEXT_RATIO_THRESHOLD's docstring for what that signals."""
    if not text:
        return 0.0
    replacement_count = text.count("\ufffd")
    pua_count = len(_PUA_RE.findall(text))
    return (replacement_count + pua_count) / len(text)


def page_infos_from_extracted_text(text: str) -> List[Dict]:
    """Recovers per-page quality info (likely_scanned / likely_garbled)
    from an already-saved extracted-text file, without re-opening the PDF.

    Returns the same shape _extract_pdf_text_sync() produces, MINUS the
    "layout" key -- whether a page was read as one column or two is a
    property of the PDF's block geometry, which the saved text no longer
    carries. Every caller of this function needs the quality flags, not
    the layout, so the key is omitted rather than guessed at.

    Equivalent by construction to the flags computed at fetch time: those
    were derived from exactly the per-page text that was then written
    into this file (see _extract_pdf_text_sync), so re-deriving them here
    reproduces the same values rather than approximating them -- and,
    unlike re-extracting the PDF, it cannot silently diverge from what
    the admin was warned about at fetch time if these thresholds are
    later tuned.

    Returns [] for text with no page markers at all (e.g. text saved by
    some future non-paginated extraction path) rather than treating the
    whole thing as one page.
    """
    matches = list(_EXTRACTED_PAGE_MARKER_RE.finditer(text))
    if not matches:
        return []

    infos: List[Dict] = []
    for i, match in enumerate(matches):
        body_start = match.end()
        body_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        page_text = text[body_start:body_end].strip()

        char_count = len(page_text)
        garbled_ratio = _garbled_ratio(page_text)
        infos.append({
            "page_no": int(match.group(1)),
            "char_count": char_count,
            "likely_scanned": char_count < MIN_CHARS_FOR_TEXT_PAGE,
            "likely_garbled": garbled_ratio > GARBLED_TEXT_RATIO_THRESHOLD,
            "garbled_ratio": round(garbled_ratio, 4),
        })
    return infos


def _detect_two_column_layout(text_blocks: List[Tuple], page_width: float) -> bool:
    """True only when a page's text blocks clearly split into two
    side-by-side groups -- a healthy number of blocks confined entirely
    to the left half, a healthy number confined entirely to the right
    half, and only a small minority (titles, running headers/footers)
    spanning the midline.

    Deliberately conservative on both thresholds: re-sorting a genuinely
    single-column page as if it had two columns would scramble otherwise-
    correct reading order, which is a worse outcome than leaving a
    genuinely two-column page in the PDF's native (possibly interleaved)
    block order -- so this only fires when the two-column signal is
    unambiguous, not on any page with a couple of blocks that happen to
    sit left/right of center (e.g. a single indented equation).

    `text_blocks` is PyMuPDF's page.get_text("blocks") output filtered to
    real text blocks -- each entry is (x0, y0, x1, y1, text, block_no,
    block_type).
    """
    if len(text_blocks) < 6:
        return False
    mid = page_width / 2
    gutter = page_width * _COLUMN_GUTTER_FRACTION
    left = [b for b in text_blocks if b[2] <= mid + gutter]
    right = [b for b in text_blocks if b[0] >= mid - gutter]
    spanning_count = len(text_blocks) - len(left) - len(right)
    return (
        len(left) >= 3
        and len(right) >= 3
        and spanning_count <= max(2, round(len(text_blocks) * 0.2))
    )


def _column_sorted_text(text_blocks: List[Tuple], page_width: float) -> str:
    """Renders a two-column page's blocks in column-then-row reading
    order: any header block above both columns, then the left column
    top-to-bottom, then any block that spans the midline but isn't a
    header/footer (rare -- e.g. a genuinely centered full-width line
    inside the column region), then the right column top-to-bottom, then
    any footer block below both columns.

    Only ever called after _detect_two_column_layout() has already
    confirmed a page actually looks two-column -- see that function's
    docstring for why this isn't attempted on every page.
    """
    mid = page_width / 2
    gutter = page_width * _COLUMN_GUTTER_FRACTION
    left = [b for b in text_blocks if b[2] <= mid + gutter]
    right = [b for b in text_blocks if b[0] >= mid - gutter]
    spanning = [b for b in text_blocks if b not in left and b not in right]

    left.sort(key=lambda b: (round(b[1], 1), b[0]))
    right.sort(key=lambda b: (round(b[1], 1), b[0]))

    col_top = min([b[1] for b in left + right], default=0.0)
    col_bottom = max([b[3] for b in left + right], default=0.0)
    header = sorted((b for b in spanning if b[3] <= col_top + 2), key=lambda b: b[1])
    footer = sorted((b for b in spanning if b[1] >= col_bottom - 2), key=lambda b: b[1])
    other_spanning = sorted(
        (b for b in spanning if b not in header and b not in footer),
        key=lambda b: b[1],
    )

    ordered = header + left + other_spanning + right + footer
    return "\n".join(b[4] for b in ordered)


class PdfFetchError(RuntimeError):
    """Fetching/validating the PDF at a given URL failed -- bad status,
    wrong content-type, too large, or not actually a PDF once downloaded.
    Caller (fetch_and_extract) turns this into ExamPaperSource.status =
    "failed" with error_message set, rather than raising past the admin
    action that triggered it."""


def _storage_dir() -> str:
    path = os.getenv("EXAM_PAPER_STORAGE_PATH", "./exam_papers")
    os.makedirs(path, exist_ok=True)
    return path


def _domain_of(url: str) -> Optional[str]:
    try:
        return urlparse(url).netloc or None
    except ValueError:
        return None


async def fetch_pdf(url: str, *, label: str) -> str:
    """Downloads a public PDF URL to local disk and returns the saved
    file's path. `label` (e.g. "paper" or "answer_key") only affects the
    saved filename, for readability when browsing the storage dir by hand.

    Deliberately a plain GET with a normal browser-like Accept header and
    a redirect limit -- this is the same request any visitor's browser
    would make against a publicly-served URL, not a private/authenticated
    API call. Raises PdfFetchError for anything that isn't a clean 200
    application/pdf response within MAX_PDF_BYTES.
    """
    # Uses a standard desktop-browser User-Agent (not a self-identifying
    # bot string) plus the Accept-Language header a real browser sends --
    # some official sources (e.g. upsc.gov.in, which runs Akamai Bot
    # Manager) 403 a request whose UA string looks like a bot/script even
    # though the PDF itself is public with no login/paywall; others (e.g.
    # jeeadv.ac.in) don't care either way. This is still a plain GET
    # against a publicly-servable URL, not an auth bypass -- it only
    # changes which header values are sent, not what's being requested or
    # what the caller is allowed to do with the response.
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        ),
        "Accept": "application/pdf,*/*",
        "Accept-Language": "en-US,en;q=0.9",
    }

    try:
        async with httpx.AsyncClient(
            follow_redirects=True, max_redirects=5, timeout=60.0, headers=headers,
        ) as client:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise PdfFetchError(
                        f"Fetch failed: HTTP {response.status_code} from {_domain_of(url) or url}"
                    )

                content_type = (response.headers.get("content-type") or "").lower()
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > MAX_PDF_BYTES:
                    raise PdfFetchError(
                        f"File too large ({int(content_length) / 1_000_000:.1f}MB, "
                        f"limit is {MAX_PDF_BYTES / 1_000_000:.0f}MB)"
                    )

                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > MAX_PDF_BYTES:
                        raise PdfFetchError(
                            f"File exceeded the {MAX_PDF_BYTES / 1_000_000:.0f}MB size limit while downloading"
                        )
    except httpx.HTTPError as exc:
        raise PdfFetchError(f"Network error fetching {_domain_of(url) or url}: {exc}") from exc

    data = bytes(chunks)
    # Trust the actual bytes over the server's declared content-type --
    # some public mirrors serve PDFs with a generic
    # application/octet-stream content-type.
    if not data.startswith(b"%PDF-"):
        raise PdfFetchError(
            f"URL did not return a PDF file (content-type was '{content_type or 'unknown'}')"
        )

    day_dir = os.path.join(_storage_dir(), datetime.utcnow().strftime("%Y-%m-%d"))
    os.makedirs(day_dir, exist_ok=True)
    filename = f"{label}_{uuid.uuid4().hex}.pdf"
    file_path = os.path.join(day_dir, filename)
    with open(file_path, "wb") as fh:
        fh.write(data)

    return file_path


def _extract_pdf_text_sync(pdf_path: str) -> Tuple[str, List[Dict]]:
    try:
        import pymupdf as fitz  # PyMuPDF -- 'pymupdf' is the current
        # import name; 'fitz' is a deprecated alias PyMuPDF still ships
        # for backwards compatibility but warns on importing directly.
    except ImportError as exc:
        raise RuntimeError(
            "Paper text extraction requires the 'pymupdf' package -- "
            "run `pip install pymupdf` (or add it to requirements.txt "
            "and reinstall) and restart the server"
        ) from exc

    doc = fitz.open(pdf_path)
    try:
        full_text_parts: List[str] = []
        pages: List[Dict] = []
        for page_no, page in enumerate(doc, start=1):
            # Real text blocks only (block_type 0 -- PyMuPDF's "blocks"
            # output also includes image blocks, type 1, which carry no
            # text and would just be noise for both column-detection and
            # ordering below).
            raw_blocks = [b for b in page.get_text("blocks") if len(b) >= 7 and b[6] == 0 and b[4].strip()]
            if _detect_two_column_layout(raw_blocks, page.rect.width):
                text = _column_sorted_text(raw_blocks, page.rect.width)
                layout = "two_column"
            else:
                # sort=True still helps the common single-column case
                # (multi-line footnotes, slightly misaligned blocks)
                # even though it isn't sufficient on its own for a true
                # two-column page -- see the module docstring.
                text = page.get_text("text", sort=True) or ""
                layout = "single_column"

            char_count = len(text.strip())
            garbled_ratio = _garbled_ratio(text)
            pages.append({
                "page_no": page_no,
                "char_count": char_count,
                "likely_scanned": char_count < MIN_CHARS_FOR_TEXT_PAGE,
                "likely_garbled": garbled_ratio > GARBLED_TEXT_RATIO_THRESHOLD,
                "garbled_ratio": round(garbled_ratio, 4),
                "layout": layout,
            })
            full_text_parts.append(f"\n\n--- Page {page_no} ---\n\n{text}")
        return "".join(full_text_parts), pages
    finally:
        doc.close()


async def extract_pdf_text(pdf_path: str) -> Tuple[str, List[Dict]]:
    """Runs the (CPU-bound, synchronous) PyMuPDF extraction off the event
    loop. Returns (full_text, per_page_info) -- see _extract_pdf_text_sync.
    Raises RuntimeError if the 'pymupdf' package isn't installed, or if
    the PDF is corrupt/unreadable."""
    try:
        return await run_in_threadpool(_extract_pdf_text_sync, pdf_path)
    except RuntimeError:
        raise
    except Exception as exc:  # corrupt PDF, password-protected, etc.
        raise RuntimeError(f"Could not read PDF: {exc}") from exc


def _save_text(text: str, *, label: str) -> str:
    day_dir = os.path.join(_storage_dir(), datetime.utcnow().strftime("%Y-%m-%d"))
    os.makedirs(day_dir, exist_ok=True)
    filename = f"{label}_{uuid.uuid4().hex}.txt"
    file_path = os.path.join(day_dir, filename)
    with open(file_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return file_path


async def fetch_and_extract(paper: ExamPaperSource) -> List[str]:
    """Mutates `paper` in place through fetching -> parsing -> fetched (or
    -> failed at either step), saving the PDF + its extracted text to disk
    and setting raw_pdf_path/extracted_text_path/fetched_at accordingly.

    Deliberately does NOT commit -- same contract as
    save_evidence_frame() in app/services/evidence_service.py -- the
    caller (see POST /admin/papers/{id}/fetch in
    app/routers/paper_ingestion.py) commits inside its own transaction so
    a status change and its triggering request are never split across
    two DB round-trips the caller doesn't control.

    Only takes the ingestion pipeline through raw-text extraction --
    turning that text into structured draft Questions happens in the
    later steps (app/services/paper_parser.py chunking ->
    app/services/paper_extraction.py Gemini extraction ->
    app/services/paper_persistence.py persistence), triggered separately
    by POST /admin/papers/{id}/parse. Returns a list of human-readable
    warnings (e.g. "3 of 24 pages look scanned") for the caller to
    surface to the admin; never raises for a *partial* result (e.g. some
    pages scanned) -- only for total failure, which instead sets
    paper.status = "failed" and paper.error_message.
    """
    warnings: List[str] = []
    paper.status = "fetching"

    try:
        paper.raw_pdf_path = await fetch_pdf(paper.source_url, label="paper")
        if paper.answer_key_url:
            try:
                paper.answer_key_pdf_path = await fetch_pdf(paper.answer_key_url, label="answer_key")
            except PdfFetchError as exc:
                # An answer key is a nice-to-have, not required -- don't
                # fail the whole ingestion over it, just note it and move
                # on. Questions from this paper simply won't be eligible
                # for answer_source="official_key" during parsing.
                warnings.append(f"Answer key fetch failed, continuing without it: {exc}")
                paper.answer_key_pdf_path = None
    except PdfFetchError as exc:
        paper.status = "failed"
        paper.error_message = str(exc)
        paper.fetched_at = now_ist()
        return warnings

    paper.fetched_at = now_ist()
    paper.status = "parsing"

    try:
        text, pages = await extract_pdf_text(paper.raw_pdf_path)
    except RuntimeError as exc:
        paper.status = "failed"
        paper.error_message = str(exc)
        return warnings

    scanned_pages = [p["page_no"] for p in pages if p["likely_scanned"]]
    if scanned_pages:
        warnings.append(
            f"{len(scanned_pages)} of {len(pages)} page(s) have little/no extractable "
            f"text and likely need OCR (pages: {', '.join(map(str, scanned_pages[:10]))}"
            f"{'…' if len(scanned_pages) > 10 else ''}) -- these will need manual "
            "review once the paper is parsed"
        )
    garbled_pages = [p["page_no"] for p in pages if p["likely_garbled"] and not p["likely_scanned"]]
    if garbled_pages:
        warnings.append(
            f"{len(garbled_pages)} of {len(pages)} page(s) have text that looks garbled "
            f"(likely a broken embedded font, common on equation-heavy pages) "
            f"(pages: {', '.join(map(str, garbled_pages[:10]))}"
            f"{'…' if len(garbled_pages) > 10 else ''}) -- these will be sent as page "
            "images to the extraction step as a fallback"
        )
    if not text.strip():
        paper.status = "failed"
        paper.error_message = "No extractable text found anywhere in the PDF -- it may be fully scanned; OCR support is not wired up yet"
        return warnings

    paper.extracted_text_path = _save_text(text, label="extracted")
    # "fetched" here means the full pre-parse pipeline (download +
    # text-layer extraction) is done and this paper is ready for the
    # structured Gemini extraction step (app/services/paper_parser.py ->
    # app/services/paper_extraction.py -> app/services/paper_persistence.py,
    # triggered by POST /admin/papers/{id}/parse) -- NOT that questions
    # exist yet. paper.status only becomes "parsed" once that step
    # actually creates draft Question rows, matching the lifecycle
    # documented on ExamPaperSource itself.
    paper.status = "fetched"
    return warnings
