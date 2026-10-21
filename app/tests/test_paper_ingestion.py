"""Tests for the layout/quality heuristics in app/services/paper_ingestion.py
-- two-column detection/reordering and garbled-text detection.

Pure-logic tests only (same convention as tests/test_paper_parser.py) --
no real PDF/PyMuPDF document is opened. _detect_two_column_layout() and
_column_sorted_text() take PyMuPDF's page.get_text("blocks") shape
directly: (x0, y0, x1, y1, text, block_no, block_type) tuples, which are
trivial to construct by hand for a fake page layout, so the geometry
logic is tested independently of ever opening a real PDF.

Covers:
    - a clearly two-column page (several blocks confined to the left
      half, several to the right, at most a couple spanning the middle)
      is detected as two-column and reordered: left column top-to-bottom
      before the right column, not interleaved by raw vertical position
    - a genuinely single-column page (every block spans most of the
      page width) is never mis-detected as two-column
    - a page with too few blocks, or too many blocks spanning the
      midline, is conservatively left as single-column (detection
      requires an unambiguous signal, not just "a couple of blocks left
      of center")
    - a header spanning the full width above two real columns, and a
      footer below them, are placed before/after the columns respectively
      rather than interleaved into either column
    - _garbled_ratio: clean text scores ~0, text dominated by Unicode
      replacement characters or Private-Use-Area codepoints (the
      broken-embedded-font signature) scores above
      GARBLED_TEXT_RATIO_THRESHOLD, and a small amount of odd characters
      in otherwise-normal text stays under threshold
"""
import unittest

from app.services.paper_ingestion import (
    GARBLED_TEXT_RATIO_THRESHOLD,
    MIN_CHARS_FOR_TEXT_PAGE,
    _column_sorted_text,
    _detect_two_column_layout,
    _garbled_ratio,
    page_infos_from_extracted_text,
)

PAGE_WIDTH = 600.0


def _block(x0, y0, x1, y1, text, block_no=0):
    """One fake PyMuPDF page.get_text("blocks") entry -- real entries are
    (x0, y0, x1, y1, text, block_no, block_type); block_type 0 = text
    (the only kind _detect_two_column_layout/_column_sorted_text ever
    see, since app/services/paper_ingestion.py already filters image
    blocks out before calling either)."""
    return (x0, y0, x1, y1, text, block_no, 0)


class DetectTwoColumnLayoutTests(unittest.TestCase):
    def test_clear_two_column_page_is_detected(self):
        left = [_block(20, 50 + i * 40, 280, 80 + i * 40, f"left para {i}") for i in range(4)]
        right = [_block(320, 50 + i * 40, 580, 80 + i * 40, f"right para {i}") for i in range(4)]
        self.assertTrue(_detect_two_column_layout(left + right, PAGE_WIDTH))

    def test_single_column_page_is_not_detected_as_two_column(self):
        blocks = [_block(20, 50 + i * 40, 580, 80 + i * 40, f"full width para {i}") for i in range(6)]
        self.assertFalse(_detect_two_column_layout(blocks, PAGE_WIDTH))

    def test_too_few_blocks_never_triggers_detection(self):
        """Even with a clean left/right split, too few total blocks is
        conservatively left alone -- see _detect_two_column_layout's own
        len(text_blocks) < 6 guard."""
        left = [_block(20, 50, 280, 80, "left")]
        right = [_block(320, 50, 580, 80, "right")]
        self.assertFalse(_detect_two_column_layout(left + right, PAGE_WIDTH))

    def test_many_spanning_blocks_prevent_detection(self):
        """A page with a couple of full-width blocks per "row" (e.g. a
        table that spans both would-be columns) must not be mistaken for
        two clean columns -- spanning_count has to stay a small minority."""
        left = [_block(20, 50 + i * 40, 280, 80 + i * 40, f"left {i}") for i in range(3)]
        right = [_block(320, 50 + i * 40, 580, 80 + i * 40, f"right {i}") for i in range(3)]
        spanning = [_block(20, 200 + i * 40, 580, 230 + i * 40, f"full width {i}") for i in range(4)]
        self.assertFalse(_detect_two_column_layout(left + right + spanning, PAGE_WIDTH))

    def test_single_indented_equation_does_not_trigger_two_column(self):
        """A handful of blocks near center (e.g. one centered equation)
        must not by itself look like "two columns" -- there's no real
        right-column group, just one or two blocks near the midline."""
        body = [_block(20, 50 + i * 40, 580, 80 + i * 40, f"para {i}") for i in range(5)]
        equation = [_block(250, 260, 350, 280, "x^2 + y^2 = 1")]
        self.assertFalse(_detect_two_column_layout(body + equation, PAGE_WIDTH))


class ColumnSortedTextTests(unittest.TestCase):
    def test_left_column_read_before_right_column(self):
        left = [
            _block(20, 50, 280, 80, "L1"),
            _block(20, 100, 280, 130, "L2"),
        ]
        right = [
            _block(320, 50, 580, 80, "R1"),
            _block(320, 100, 580, 130, "R2"),
        ]
        # Deliberately interleaved input order (as PyMuPDF's native block
        # order for a real two-column PDF often is) -- output order must
        # still be column-then-row, not input order or raw y-position.
        result = _column_sorted_text([right[0], left[0], right[1], left[1]], PAGE_WIDTH)
        lines = result.split("\n")
        self.assertEqual(lines, ["L1", "L2", "R1", "R2"])

    def test_full_width_header_comes_before_both_columns(self):
        header = [_block(20, 10, 580, 35, "EXAM TITLE HEADER")]
        left = [_block(20, 50, 280, 80, "L1")]
        right = [_block(320, 50, 580, 80, "R1")]
        result = _column_sorted_text(header + left + right, PAGE_WIDTH)
        lines = result.split("\n")
        self.assertEqual(lines[0], "EXAM TITLE HEADER")
        self.assertIn("L1", lines)
        self.assertIn("R1", lines)
        self.assertLess(lines.index("EXAM TITLE HEADER"), lines.index("L1"))
        self.assertLess(lines.index("EXAM TITLE HEADER"), lines.index("R1"))

    def test_full_width_footer_comes_after_both_columns(self):
        left = [_block(20, 50, 280, 80, "L1")]
        right = [_block(320, 50, 580, 80, "R1")]
        footer = [_block(20, 700, 580, 720, "Page 4 of 20")]
        result = _column_sorted_text(left + right + footer, PAGE_WIDTH)
        lines = result.split("\n")
        self.assertEqual(lines[-1], "Page 4 of 20")

    def test_rows_within_a_column_stay_top_to_bottom(self):
        # Out-of-order input for the left column -- output must still be
        # sorted by vertical position within that column.
        left = [
            _block(20, 300, 280, 330, "L-bottom"),
            _block(20, 50, 280, 80, "L-top"),
            _block(20, 175, 280, 205, "L-middle"),
        ]
        result = _column_sorted_text(left, PAGE_WIDTH)
        self.assertEqual(result.split("\n"), ["L-top", "L-middle", "L-bottom"])


class GarbledRatioTests(unittest.TestCase):
    def test_clean_text_scores_near_zero(self):
        text = "The quick brown fox jumps over the lazy dog. " * 5
        self.assertLess(_garbled_ratio(text), GARBLED_TEXT_RATIO_THRESHOLD)

    def test_text_dominated_by_replacement_characters_is_garbled(self):
        text = "\ufffd" * 50 + "some real text"
        self.assertGreater(_garbled_ratio(text), GARBLED_TEXT_RATIO_THRESHOLD)

    def test_text_dominated_by_private_use_area_glyphs_is_garbled(self):
        """The classic broken-embedded-math-font signature: PyMuPDF
        falling back to raw glyph IDs in the PUA range instead of real
        Unicode characters -- common on equation-heavy pages with a
        subset font and no ToUnicode CMap."""
        pua_glyphs = "".join(chr(0xE000 + i) for i in range(50))
        text = pua_glyphs + "some real text around it"
        self.assertGreater(_garbled_ratio(text), GARBLED_TEXT_RATIO_THRESHOLD)

    def test_a_few_odd_characters_in_normal_text_stays_under_threshold(self):
        """One or two unusual characters in an otherwise long, clean
        passage (e.g. a single unrecognized symbol) must not trip the
        garbled flag -- only a page that's substantially broken should."""
        text = "A perfectly normal paragraph of exam text. " * 20 + "\ufffd"
        self.assertLess(_garbled_ratio(text), GARBLED_TEXT_RATIO_THRESHOLD)

    def test_empty_text_is_not_garbled(self):
        self.assertEqual(_garbled_ratio(""), 0.0)


class PageInfosFromExtractedTextTests(unittest.TestCase):
    """page_infos_from_extracted_text() re-derives the per-page
    likely_scanned/likely_garbled flags from an already-saved extracted-
    text file, so app/services/paper_persistence.py can decide which
    chunks get a page-image fallback without a second full PyMuPDF pass
    over the raw PDF.

    The saved text is exactly what those flags were computed from at
    fetch time (see _extract_pdf_text_sync), so these tests assert the
    re-derived values match what that original computation would have
    produced -- not merely that they're plausible.
    """

    def _paged(self, *bodies: str) -> str:
        """Same shape _extract_pdf_text_sync() actually saves."""
        return "".join(
            f"\n\n--- Page {i} ---\n\n{body}"
            for i, body in enumerate(bodies, start=1)
        )

    def test_page_numbers_and_order_are_recovered(self):
        text = self._paged("first page text", "second page text", "third page text")
        infos = page_infos_from_extracted_text(text)
        self.assertEqual([p["page_no"] for p in infos], [1, 2, 3])

    def test_char_count_excludes_the_page_marker_itself(self):
        body = "x" * 100
        infos = page_infos_from_extracted_text(self._paged(body))
        self.assertEqual(infos[0]["char_count"], 100)

    def test_low_text_page_is_flagged_likely_scanned(self):
        text = self._paged("a" * (MIN_CHARS_FOR_TEXT_PAGE + 50), "tiny")
        infos = page_infos_from_extracted_text(text)
        self.assertFalse(infos[0]["likely_scanned"])
        self.assertTrue(infos[1]["likely_scanned"])

    def test_garbled_page_is_flagged_likely_garbled(self):
        clean = "A perfectly normal paragraph of exam text. " * 10
        garbled = "".join(chr(0xE000 + i) for i in range(60)) + " some text"
        infos = page_infos_from_extracted_text(self._paged(clean, garbled))
        self.assertFalse(infos[0]["likely_garbled"])
        self.assertTrue(infos[1]["likely_garbled"])

    def test_flags_match_what_the_original_extraction_would_have_computed(self):
        """The whole point of re-deriving rather than re-extracting: the
        values must be identical to the fetch-time computation, which is
        len(text.strip()) for char_count and _garbled_ratio(text) for the
        garbled check -- not an approximation of them."""
        body = "Question 1. " + "\ufffd" * 5 + " some readable text here too."
        infos = page_infos_from_extracted_text(self._paged(body))
        self.assertEqual(infos[0]["char_count"], len(body.strip()))
        self.assertEqual(infos[0]["garbled_ratio"], round(_garbled_ratio(body.strip()), 4))

    def test_text_with_no_page_markers_returns_empty(self):
        """Never treats unmarked text as a single page -- a caller with no
        page info should get nothing and fall back to text-only
        extraction, not a bogus \"page 1\" flag."""
        self.assertEqual(page_infos_from_extracted_text("just some text"), [])
        self.assertEqual(page_infos_from_extracted_text(""), [])

    def test_layout_key_is_not_fabricated(self):
        """Column layout is a property of the PDF's block geometry, which
        the saved text no longer carries -- the key must be absent, never
        guessed."""
        infos = page_infos_from_extracted_text(self._paged("some text"))
        self.assertNotIn("layout", infos[0])


class ModuleConstantsSanityTests(unittest.TestCase):
    """These constants gate real production behaviour (which pages get
    flagged likely_scanned/likely_garbled and therefore get the
    page-image fallback in paper_extraction.py) -- a test asserting their
    existence and basic sanity catches an accidental deletion/rename
    that would otherwise only surface as a silent behaviour change."""

    def test_min_chars_threshold_is_a_small_positive_number(self):
        self.assertGreater(MIN_CHARS_FOR_TEXT_PAGE, 0)
        self.assertLess(MIN_CHARS_FOR_TEXT_PAGE, 500)

    def test_garbled_threshold_is_a_small_fraction(self):
        self.assertGreater(GARBLED_TEXT_RATIO_THRESHOLD, 0)
        self.assertLess(GARBLED_TEXT_RATIO_THRESHOLD, 0.5)


if __name__ == "__main__":
    unittest.main()
