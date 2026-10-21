"""On-demand PDF page-to-image rendering -- the page-image fallback for
previous-year paper ingestion (app/services/paper_ingestion.py,
app/services/paper_extraction.py).

Deliberately its own tiny module rather than folded into
paper_ingestion.py (which is about pulling the *text* layer out) or
paper_extraction.py (which is about the *Gemini* call) -- rendering a
page to a PNG is a distinct, reusable concern with its own narrow
dependency surface (PyMuPDF's Pixmap), and keeping it separate means a
future caller (e.g. the admin review UI wanting to show "here's page 7"
without going through the AI-extraction path at all) can import just
this, without pulling in either of those larger modules.

Only ever called for a SPECIFIC page number that something upstream has
already flagged as ambiguous (likely_scanned, likely_garbled -- see
app/services/paper_ingestion.py's per-page info) -- never renders every
page of a paper, matching that module's own "only use page images for
ambiguous content, not the whole document" cost-optimization goal.
"""
import base64
import logging

logger = logging.getLogger(__name__)

# 2x zoom (roughly 144 DPI, since a PDF's native unit is 72 DPI) is enough
# for Gemini to read exam-paper-sized text/equations clearly without
# producing an unnecessarily large image for a single-page fallback --
# not a print-quality render, just enough for the model to read.
RENDER_ZOOM = 2.0

# A rendered exam page at RENDER_ZOOM is normally well under this --
# guards against an unexpectedly huge page (e.g. a PDF with an oversized
# page geometry) turning into a multi-tens-of-MB image sent to Gemini.
MAX_RENDER_BYTES = 8 * 1024 * 1024


class PageRenderError(RuntimeError):
    """Raised when a specific page can't be rendered -- bad page number,
    corrupt/unreadable PDF, the 'pymupdf' package isn't installed, or the
    render came out larger than MAX_RENDER_BYTES. Callers should treat
    this the same as "no image fallback available for this page" and
    fall back to text-only extraction rather than failing the whole
    paper over one page's image not being available -- see how
    app/services/paper_extraction.py handles this.
    """


def render_page_to_png_bytes(pdf_path: str, page_no: int) -> bytes:
    """Renders one 1-based page number of `pdf_path` to PNG bytes.

    Synchronous/CPU-bound, same as _extract_pdf_text_sync() in
    app/services/paper_ingestion.py -- callers on the async path should
    run this via run_in_threadpool rather than awaiting it directly.
    """
    try:
        import pymupdf as fitz  # PyMuPDF -- 'pymupdf' is the current
        # import name; 'fitz' is a deprecated alias PyMuPDF still ships
        # for backwards compatibility but warns on importing directly.
    except ImportError as exc:
        raise PageRenderError(
            "Page rendering requires the 'pymupdf' package (already a "
            "project dependency -- see requirements.txt) but it could "
            "not be imported in this environment"
        ) from exc

    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise PageRenderError(f"Could not open PDF at '{pdf_path}': {exc}") from exc

    try:
        if not (1 <= page_no <= doc.page_count):
            raise PageRenderError(
                f"Page {page_no} is out of range for '{pdf_path}' "
                f"({doc.page_count} page(s))"
            )
        page = doc[page_no - 1]
        matrix = fitz.Matrix(RENDER_ZOOM, RENDER_ZOOM)
        pixmap = page.get_pixmap(matrix=matrix)
        data = pixmap.tobytes("png")
    except PageRenderError:
        raise
    except Exception as exc:
        raise PageRenderError(f"Could not render page {page_no} of '{pdf_path}': {exc}") from exc
    finally:
        doc.close()

    if len(data) > MAX_RENDER_BYTES:
        raise PageRenderError(
            f"Rendered page {page_no} is {len(data) / 1_000_000:.1f}MB, "
            f"over the {MAX_RENDER_BYTES / 1_000_000:.0f}MB fallback limit"
        )
    return data


def render_page_to_base64(pdf_path: str, page_no: int) -> str:
    """Same as render_page_to_png_bytes, base64-encoded -- the shape
    app/services/paper_extraction.py needs to attach an image part to a
    Gemini request."""
    return base64.b64encode(render_page_to_png_bytes(pdf_path, page_no)).decode("ascii")


# Padding added around a requested diagram crop, as a fraction of the
# crop's own width/height -- a model-supplied box tends to hug the
# diagram's ink fairly tightly (or even clip a label/axis right at the
# edge), so a margin keeps the cropped image from looking uncomfortably
# tight around the figure. Clamped to the page's own bounds below, so
# this never raises just because the diagram already sits near a page
# edge.
#
# Widened from an earlier 0.04 (4%) after a real paper (JEE Main 2025,
# 22 Jan Shift 1, Q28 -- a disc-with-a-hole moment-of-inertia figure)
# showed the model's own diagram_bbox can be off by considerably more
# than 4% of the box's size in practice: that crop clipped a line of the
# question's own text in at the top (the box started too high) AND cut
# off the right portion of the figure itself (the box ended too early)
# -- the model's box was both mis-positioned and too narrow, not just
# drawn a few pixels tight around otherwise-correct edges. A 4% margin
# cannot absorb an error of that size; a considerably larger one gives a
# same-order-of-magnitude cushion for the model's box to be wrong by,
# without reproducing the same cut-off crop. This trades a little extra
# surrounding whitespace/text on an already-well-drawn box, which is the
# right trade here -- a crop with too much margin is still fully
# readable; a crop missing part of the actual diagram is not.
DIAGRAM_CROP_PADDING_FRACTION = 0.20


def pages_with_embedded_images(pdf_path: str) -> set:
    """Page numbers (1-based) that have at least one embedded raster
    image, per PyMuPDF's own page.get_images() -- a cheap, deterministic,
    non-AI signal that a page likely contains a diagram/figure/graph.

    Used by app/services/paper_persistence.py to union these pages into
    flagged_pages alongside the existing likely_scanned/likely_garbled/
    matching-table signals -- WITHOUT this, a page that reads perfectly
    fine as plain text (most diagram-bearing exam pages do -- the
    surrounding question text extracts normally, only the figure itself
    doesn't) would never get its image rendered and attached to the
    Gemini call at all, so has_diagram could be set true with no image
    ever available to crop a diagram_bbox out of. Mirrors this module's
    existing "only ever render a SPECIFIC flagged page, never every page
    of the document" cost-optimization goal -- this just adds one more,
    cheap way for a page to earn that flag.

    Returns an empty set (never raises) if the PDF can't be opened or
    'pymupdf' isn't installed -- same "missing fallback is not itself a
    reason to fail the paper" posture as render_page_to_png_bytes's
    PageRenderError callers use, just at the set-of-pages level instead
    of the single-page level.
    """
    try:
        import pymupdf as fitz
    except ImportError:
        logger.warning("pages_with_embedded_images: 'pymupdf' not importable, skipping")
        return set()

    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        logger.warning("pages_with_embedded_images: could not open '%s': %s", pdf_path, exc)
        return set()

    pages = set()
    try:
        for page_index in range(doc.page_count):
            try:
                if doc[page_index].get_images(full=False):
                    pages.add(page_index + 1)  # 1-based, matching this module's convention
            except Exception as exc:
                logger.warning(
                    "pages_with_embedded_images: could not inspect page %d of '%s': %s",
                    page_index + 1, pdf_path, exc,
                )
    finally:
        doc.close()
    return pages


def render_page_region_to_png_bytes(pdf_path: str, page_no: int, bbox_0_1000: list) -> bytes:
    """Renders and crops one 1-based page number of `pdf_path` to just the
    region described by `bbox_0_1000` -- [ymin, xmin, ymax, xmax], each
    0-1000, normalized to that page's own dimensions (the same
    convention app/schemas/paper_extraction.py's ExtractedQuestion.
    diagram_bbox is validated against -- see that field's docstring for
    why this scale was chosen).

    A small margin (DIAGRAM_CROP_PADDING_FRACTION) is added around the
    requested box and clamped to the page's own bounds, so a
    tightly-drawn model box doesn't crop flush against the diagram's
    ink. Raises PageRenderError for the same reasons
    render_page_to_png_bytes does (bad page number, corrupt/unreadable
    PDF, missing 'pymupdf', oversized render), plus a malformed bbox --
    callers should treat all of these as "no crop available for this
    question" and leave Question.image_url unset rather than failing
    the whole paper over one question's diagram.

    Synchronous/CPU-bound, same as render_page_to_png_bytes -- callers on
    the async path should run this via run_in_threadpool.
    """
    if not bbox_0_1000 or len(bbox_0_1000) != 4:
        raise PageRenderError(f"Malformed diagram bbox for page {page_no}: {bbox_0_1000!r}")
    ymin, xmin, ymax, xmax = bbox_0_1000
    if not (0 <= ymin < ymax <= 1000 and 0 <= xmin < xmax <= 1000):
        raise PageRenderError(f"Degenerate diagram bbox for page {page_no}: {bbox_0_1000!r}")

    try:
        import pymupdf as fitz
    except ImportError as exc:
        raise PageRenderError(
            "Page rendering requires the 'pymupdf' package (already a "
            "project dependency -- see requirements.txt) but it could "
            "not be imported in this environment"
        ) from exc

    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise PageRenderError(f"Could not open PDF at '{pdf_path}': {exc}") from exc

    try:
        if not (1 <= page_no <= doc.page_count):
            raise PageRenderError(
                f"Page {page_no} is out of range for '{pdf_path}' "
                f"({doc.page_count} page(s))"
            )
        page = doc[page_no - 1]
        page_w, page_h = page.rect.width, page.rect.height

        # Normalized 0-1000 -> page points, then pad by a fraction of
        # the box's own size, then clamp to the page's own bounds.
        x0, x1 = xmin / 1000 * page_w, xmax / 1000 * page_w
        y0, y1 = ymin / 1000 * page_h, ymax / 1000 * page_h
        pad_x = (x1 - x0) * DIAGRAM_CROP_PADDING_FRACTION
        pad_y = (y1 - y0) * DIAGRAM_CROP_PADDING_FRACTION
        clip = fitz.Rect(
            max(0.0, x0 - pad_x), max(0.0, y0 - pad_y),
            min(page_w, x1 + pad_x), min(page_h, y1 + pad_y),
        )

        matrix = fitz.Matrix(RENDER_ZOOM, RENDER_ZOOM)
        pixmap = page.get_pixmap(matrix=matrix, clip=clip)
        data = pixmap.tobytes("png")
    except PageRenderError:
        raise
    except Exception as exc:
        raise PageRenderError(f"Could not crop page {page_no} of '{pdf_path}': {exc}") from exc
    finally:
        doc.close()

    if len(data) > MAX_RENDER_BYTES:
        raise PageRenderError(
            f"Cropped region of page {page_no} is {len(data) / 1_000_000:.1f}MB, "
            f"over the {MAX_RENDER_BYTES / 1_000_000:.0f}MB limit"
        )
    return data
