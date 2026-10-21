"""Tests for app/services/paper_parser.py -- chunking a paper's extracted
text into LLM-ready ParsedChunks.

Pure-logic tests only (same convention as tests/test_paper_extraction.py,
tests/test_paper_persistence.py) -- no database, no PDF, no network.
chunk_text() and its helpers are exercised directly against constructed
text strings that mimic what app/services/paper_ingestion.py actually
saves (including the "--- Page N ---" markers it writes between pages).

Covers:
    - question-start regex: every positive pattern from the task spec
      (1. / 1) / 01. / Q1. / Q1) / Q.1 / Question 1 / Question 1.)
      and every negative case (2 apples / 3 kg / 10 cm / 2025) -- checked
      both via chunk_text()'s question count and directly against
      _QUESTION_START_RE so a regex-level regression is caught even if
      chunk-packing happens to mask it
    - a question spanning two pages keeps start_page != end_page and
      is never split into two separate questions
    - repeated header/footer boilerplate is stripped before chunking
      but never removes real question text
    - "SECTION A - PHYSICS" / "PART II" style headers always force a
      chunk boundary, never counted as a question themselves
    - a paper with no recognizable question markers still returns one
      chunk (the whole text), never silently dropped
    - a normal single-column paper with no sections/footers chunks
      cleanly into groups of 5-10 questions without cutting one in half
"""
import unittest

from app.services.paper_parser import (
    MAX_QUESTIONS_PER_CHUNK,
    MIN_QUESTIONS_PER_CHUNK,
    _QUESTION_START_RE,
    chunk_text,
    strip_repeated_boilerplate,
)


def _paged(*page_bodies: str) -> str:
    """Builds text in the same "--- Page N ---" shape
    _extract_pdf_text_sync() in paper_ingestion.py actually saves."""
    parts = []
    for i, body in enumerate(page_bodies, start=1):
        parts.append(f"\n\n--- Page {i} ---\n\n{body}")
    return "".join(parts)


# Deliberately varied per-question stems (never identical text across
# questions) -- boilerplate stripping matches on whole normalized lines,
# and a fixture that reused the exact same stem for every question would
# make the (real, per-question) "N. <stem>" line itself look like a
# repeated header/footer after digit-normalization, which a real paper
# (where every question's wording actually differs) would never trigger.
_STEM_WORDS = [
    "acceleration", "velocity", "resistance", "enthalpy", "genotype",
    "momentum", "equilibrium", "wavelength", "catalyst", "mitosis",
    "torque", "voltage", "isotope", "diffusion", "refraction",
    "entropy", "chromosome", "capacitance", "oxidation", "gravity",
    "friction", "polarity", "inertia", "frequency", "amplitude",
]


def _mcq(number: int, stem: str = None) -> str:
    if stem is None:
        stem = f"What best describes {_STEM_WORDS[number % len(_STEM_WORDS)]} in this context?"
    return (
        f"{number}. {stem}\n"
        f"(A) Option A\n(B) Option B\n(C) Option C\n(D) Option D\n"
    )


class QuestionStartRegexTests(unittest.TestCase):
    """Direct regex checks -- catches a regression even if chunk-packing
    would otherwise mask it (e.g. a false negative just means one fewer
    detected boundary, not a visibly different chunk count)."""

    def _matches(self, line: str) -> bool:
        return bool(_QUESTION_START_RE.match(line))

    def test_positive_bare_number_dot(self):
        self.assertTrue(self._matches("1. What is the capital of France?"))

    def test_positive_bare_number_paren(self):
        self.assertTrue(self._matches("2) What is the capital of France?"))

    def test_positive_zero_padded_number(self):
        self.assertTrue(self._matches("01. What is the capital of France?"))

    def test_positive_q_dot_number_dot(self):
        self.assertTrue(self._matches("Q1. What is the capital of France?"))

    def test_positive_q_number_paren(self):
        self.assertTrue(self._matches("Q1) What is the capital of France?"))

    def test_positive_q_dot_number_no_punctuation(self):
        self.assertTrue(self._matches("Q.1\n"))
        self.assertTrue(self._matches("Q.1 What is the capital of France?"))

    def test_positive_question_word_number(self):
        self.assertTrue(self._matches("Question 1 What is the capital of France?"))

    def test_positive_question_word_number_dot(self):
        self.assertTrue(self._matches("Question 1. What is the capital of France?"))

    def test_negative_number_then_unit_word(self):
        self.assertFalse(self._matches("2 apples"))

    def test_negative_number_then_kg(self):
        self.assertFalse(self._matches("3 kg"))

    def test_negative_number_then_cm(self):
        self.assertFalse(self._matches("10 cm"))

    def test_negative_bare_year(self):
        self.assertFalse(self._matches("2025"))

    def test_negative_year_in_sentence(self):
        self.assertFalse(self._matches("2025 was a leap year"))

    def test_negative_bare_number_immediately_followed_by_option_marker(self):
        """Real failure mode confirmed against the fetched JEE Advanced
        2025 Paper 1 PDF: PyMuPDF's plain-text extraction linearizes a
        fraction like 2√2/3 into separate lines, leaving a bare
        leftover denominator ("3)") immediately before that same
        question's own "(C)" option marker -- on the very next line, not
        the same one. Must never be read as a new question start; a real
        question is never immediately followed by its own first option
        with nothing else in between."""
        self.assertFalse(self._matches("3) \n(C) \nOption text\n"))
        self.assertFalse(self._matches("2) \nD) \nOption text\n"))

    def test_negative_bare_number_followed_by_option_marker_same_line(self):
        self.assertFalse(self._matches("3) (C) Option text"))

    def test_positive_bare_number_still_recognized_when_followed_by_prose(self):
        """The option-marker guard above must not overreach -- a genuine
        bare-number question start followed by real question text (not
        an option marker) is unaffected."""
        self.assertTrue(self._matches("3. A conducting square loop initially lies flat."))
        self.assertTrue(self._matches("3) A conducting square loop initially lies flat."))


class ChunkTextQuestionDetectionTests(unittest.TestCase):
    """Same positive/negative cases, exercised end-to-end through
    chunk_text() so the question count it reports matches reality."""

    def test_recognizes_every_positive_numbering_style(self):
        text = _paged(
            "1. First question?\n(A) a\n(B) b\n"
            "Q2) Second question?\n(A) a\n(B) b\n"
            "Q.3\nThird question?\n(A) a\n(B) b\n"
            "Question 4 Fourth question?\n(A) a\n(B) b\n"
            "Question 5. Fifth question?\n(A) a\n(B) b\n"
        )
        chunks = chunk_text(text)
        total_questions = sum(c.approx_question_count for c in chunks)
        self.assertEqual(total_questions, 5)

    def test_negative_cases_do_not_inflate_question_count(self):
        text = _paged(
            "1. A recipe needs 2 apples, 3 kg of flour, and 10 cm of "
            "vanilla pod, prepared in 2025.\n(A) a\n(B) b\n"
            "2. Second real question?\n(A) a\n(B) b\n"
        )
        chunks = chunk_text(text)
        total_questions = sum(c.approx_question_count for c in chunks)
        self.assertEqual(total_questions, 2)
        # The numbers inside question 1's own body must still be present
        # in the chunk text (never stripped/lost), just not counted as
        # separate questions.
        joined = "\n".join(c.text for c in chunks)
        self.assertIn("2 apples", joined)
        self.assertIn("3 kg", joined)
        self.assertIn("10 cm", joined)
        self.assertIn("2025", joined)

    def test_linearized_fraction_fragment_does_not_fracture_a_question(self):
        """End-to-end regression for the real JEE Advanced PDF finding:
        a question whose text contains a fraction that PyMuPDF split
        across lines (leaving a bare "3)" right before that question's
        own "(C)" option) must stay ONE question in ONE chunk -- not get
        fractured into two ParsedChunks, which would hand Gemini a
        truncated question plus an orphaned, context-free option list as
        a second bogus "question"."""
        text = _paged(
            "6. A question whose answer involves a fraction such as\n"
            "2\u221a2\n"
            "3) \n"
            "(A) 2\n(B) \u221a2\n(C) \n2\u221a2\n3 \n(D) 4\n"
            "7. A second, genuinely distinct question follows.\n(A) a\n(B) b\n"
        )
        chunks = chunk_text(text)
        total_questions = sum(c.approx_question_count for c in chunks)
        self.assertEqual(total_questions, 2)
        joined = "\n".join(c.text for c in chunks)
        # The fraction fragment itself must still survive verbatim in the
        # chunk text -- only its misdetection as a question boundary is
        # fixed, never the text itself.
        self.assertIn("2\u221a2", joined)


class MultiPageQuestionTests(unittest.TestCase):
    def test_question_spanning_two_pages_stays_one_question_with_page_range(self):
        text = _paged(
            "18. An earlier question, fully on page 1?\n(A) a\n(B) b\n"
            "19. This question begins here on page 1",
            "and continues here on page 2 after the break.\n"
            "(A) a\n(B) b\n(C) c\n(D) d\n"
            "20. A new question that starts cleanly on page 2.\n(A) a\n(B) b\n",
        )
        chunks = chunk_text(text)
        self.assertEqual(len(chunks), 1)
        chunk = chunks[0]
        # 3 distinct questions detected, not 4 -- question 19's text is
        # never split into two separate question blocks just because a
        # page boundary falls in the middle of it.
        self.assertEqual(chunk.approx_question_count, 3)
        self.assertIn("continues here on page 2", chunk.text)
        # The chunk as a whole spans both pages.
        self.assertEqual(chunk.start_page, 1)
        self.assertEqual(chunk.end_page, 2)


class BoilerplateStrippingTests(unittest.TestCase):
    def test_repeated_header_footer_is_stripped(self):
        pages = []
        for i in range(1, 6):
            pages.append(
                f"JEE ADVANCED 2025\n"
                f"{_mcq(i)}"
                f"Page {i} of 5"
            )
        text = _paged(*pages)
        cleaned = strip_repeated_boilerplate(text)
        self.assertNotIn("JEE ADVANCED 2025", cleaned)
        self.assertNotIn("Page 1 of 5", cleaned)
        self.assertNotIn("Page 3 of 5", cleaned)
        # Real, distinct-per-question text must survive -- derived the same
        # way _mcq() picks its stem word, rather than hardcoded, so this
        # can't silently drift out of sync with _mcq()'s own indexing.
        for i in range(1, 6):
            self.assertIn(_STEM_WORDS[i % len(_STEM_WORDS)], cleaned)

    def test_boilerplate_stripping_does_not_touch_short_papers(self):
        """Under 3 pages, stripping is a documented no-op -- a single
        coincidental repeat on a 2-page paper must not be treated as
        boilerplate."""
        text = _paged(
            "COVER NOTE\n" + _mcq(1),
            "COVER NOTE\n" + _mcq(2),
        )
        cleaned = strip_repeated_boilerplate(text)
        self.assertEqual(cleaned, text)

    def test_stripping_is_applied_before_chunking(self):
        pages = []
        for i in range(1, 6):
            pages.append(f"RUNNING HEADER\n{_mcq(i)}")
        text = _paged(*pages)
        chunks = chunk_text(text)
        joined = "\n".join(c.text for c in chunks)
        self.assertNotIn("RUNNING HEADER", joined)
        self.assertEqual(sum(c.approx_question_count for c in chunks), 5)


class SectionBoundaryTests(unittest.TestCase):
    def test_section_header_forces_a_chunk_boundary(self):
        physics_qs = "".join(_mcq(i) for i in range(1, 4))
        chemistry_qs = "".join(_mcq(i) for i in range(4, 7))
        text = _paged(
            f"SECTION A - PHYSICS\n{physics_qs}"
            f"SECTION B - CHEMISTRY\n{chemistry_qs}"
        )
        chunks = chunk_text(text)
        # Even though 6 questions total is well under MAX_QUESTIONS_PER_CHUNK,
        # the section header must still force a split into (at least) two
        # chunks so physics/chemistry questions never share one chunk.
        self.assertGreaterEqual(len(chunks), 2)
        for chunk in chunks:
            has_physics = "SECTION A" in chunk.text
            has_chemistry = "SECTION B" in chunk.text
            self.assertFalse(has_physics and has_chemistry)

    def test_section_header_itself_is_not_counted_as_a_question(self):
        text = _paged(f"SECTION A - PHYSICS\n{_mcq(1)}{_mcq(2)}")
        chunks = chunk_text(text)
        self.assertEqual(sum(c.approx_question_count for c in chunks), 2)

    def test_part_style_header_also_forces_boundary(self):
        text = _paged(f"PART II\n{_mcq(1)}PART III\n{_mcq(2)}")
        chunks = chunk_text(text)
        self.assertGreaterEqual(len(chunks), 2)


class NoMarkersFallbackTests(unittest.TestCase):
    def test_text_with_no_question_markers_is_not_silently_lost(self):
        text = _paged("This is just a paragraph of unstructured prose with no numbering at all.")
        chunks = chunk_text(text)
        self.assertEqual(len(chunks), 1)
        self.assertIn("unstructured prose", chunks[0].text)
        self.assertEqual(chunks[0].approx_question_count, 0)

    def test_empty_text_returns_no_chunks(self):
        self.assertEqual(chunk_text(""), [])
        self.assertEqual(chunk_text("   \n\n  "), [])


class SingleColumnChunkPackingTests(unittest.TestCase):
    def test_normal_paper_chunks_into_five_to_ten_question_groups(self):
        pages = []
        qn = 1
        for page in range(1, 6):
            body = "".join(_mcq(qn + i) for i in range(5))
            pages.append(body)
            qn += 5
        text = _paged(*pages)  # 25 questions total, 5 per page
        chunks = chunk_text(text)

        total_questions = sum(c.approx_question_count for c in chunks)
        self.assertEqual(total_questions, 25)

        for i, chunk in enumerate(chunks):
            self.assertLessEqual(chunk.approx_question_count, MAX_QUESTIONS_PER_CHUNK)
            # The very last chunk may legitimately fall under the floor
            # if there simply aren't enough remaining questions.
            if i < len(chunks) - 1:
                self.assertGreaterEqual(chunk.approx_question_count, MIN_QUESTIONS_PER_CHUNK)

    def test_chunks_are_sequentially_indexed(self):
        pages = ["".join(_mcq(i) for i in range(1, 21))]
        text = _paged(*pages)
        chunks = chunk_text(text)
        self.assertEqual([c.index for c in chunks], list(range(len(chunks))))


if __name__ == "__main__":
    unittest.main()
