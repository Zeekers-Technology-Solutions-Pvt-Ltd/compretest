"""Tests for app/services/paper_persistence.py -- turning validated
ExtractedQuestion objects into draft Question rows.

No live database is used (this project has no async-DB test fixture
convention -- see tests/test_paper_extraction.py and
tests/test_syllabus_parser.py, both pure-logic/mocked-boundary): the
pure mapping/dedup functions (build_question_kwargs, is_duplicate,
question_signature) are exercised directly, and persist_parsed_paper's
early guard rails are exercised against a mocked AsyncSession (db.get
mocked out) so its validation logic runs without a real connection.

Covers:
    - a draft Question is built with status="draft", never "approved"
    - correct_option/correct_options are never populated and
      answer_source is always "manual" -- no LLM guess is ever asserted
      as an official answer (even when the paper had an answer key --
      this pipeline never sets one)
    - question_number is preserved via order_index; 0 when unknown
    - options are preserved verbatim, in source order
    - confidence_score is copied through and clamped to [0, 1]
    - tags mark source="paper_ocr" (the existing project convention) and
      needs_review/has_diagram flags survive onto the Question
    - subject/chapter pass through exactly as given (this function does
      not re-validate them -- that already happened upstream in
      app/schemas/paper_extraction.py::validate_against_allowed(), so a
      new subject/chapter can never be invented at this layer either)
    - duplicate protection: same normalized text, or same nonzero
      (subject, question_number) pair, is treated as a duplicate;
      question_number 0/None is never used for matching. Scoped by
      subject (not bare number) because a real mixed-subject exam paper
      (confirmed against an actual JEE Advanced 2025 Paper 1 PDF) numbers
      each subject's questions independently from 1 -- see
      CrossSubjectDuplicateRegressionTests below for the real bug this
      guards against.
    - persist_parsed_paper refuses to run on a paper that isn't fetched
      yet, and on a paper with no owner_id, before touching anything else
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.schemas.paper_extraction import ExtractedOption, ExtractedQuestion
from app.services.paper_parser import PaperParserError
from app.services.paper_persistence import (
    ExistingQuestionKeys,
    _load_existing_keys,
    build_question_kwargs,
    is_duplicate,
    persist_parsed_paper,
    question_signature,
)


def _fake_paper(**overrides):
    defaults = dict(id=42, owner_id=7, organization_id=3)
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _extracted(**overrides) -> ExtractedQuestion:
    defaults = dict(
        question_number=5,
        question_text="What is the SI unit of force?",
        options=[
            ExtractedOption(key="A", text="Joule"),
            ExtractedOption(key="B", text="Newton"),
            ExtractedOption(key="C", text="Watt"),
            ExtractedOption(key="D", text="Pascal"),
        ],
        subject="Physics",
        chapter="Laws of Motion",
        difficulty="easy",
        confidence_score=0.87,
        needs_review=False,
        has_diagram=False,
    )
    defaults.update(overrides)
    return ExtractedQuestion(**defaults)


class BuildQuestionKwargsTests(unittest.TestCase):
    def test_status_is_always_draft(self):
        kwargs = build_question_kwargs(_extracted(), paper=_fake_paper(), batch_id=1)
        self.assertEqual(kwargs["status"], "draft")

    def test_never_asserts_an_answer(self):
        """No matter how confident the extraction, this layer must never
        populate a correct answer or claim it's an official one."""
        kwargs = build_question_kwargs(
            _extracted(confidence_score=0.99, needs_review=False),
            paper=_fake_paper(),
            batch_id=1,
        )
        self.assertIsNone(kwargs["correct_option"])
        self.assertEqual(kwargs["correct_options"], [])
        self.assertEqual(kwargs["answer_source"], "manual")

    def test_preserves_question_number_via_order_index(self):
        kwargs = build_question_kwargs(
            _extracted(question_number=17), paper=_fake_paper(), batch_id=1
        )
        self.assertEqual(kwargs["order_index"], 17)

    def test_unknown_question_number_defaults_to_zero(self):
        kwargs = build_question_kwargs(
            _extracted(question_number=None), paper=_fake_paper(), batch_id=1
        )
        self.assertEqual(kwargs["order_index"], 0)

    def test_options_preserved_verbatim_in_order(self):
        kwargs = build_question_kwargs(_extracted(), paper=_fake_paper(), batch_id=1)
        self.assertEqual(kwargs["options"], ["Joule", "Newton", "Watt", "Pascal"])

    def test_confidence_copied_and_clamped(self):
        kwargs = build_question_kwargs(
            _extracted(confidence_score=1.5), paper=_fake_paper(), batch_id=1
        )
        self.assertEqual(kwargs["confidence_score"], 1.0)

        kwargs = build_question_kwargs(
            _extracted(confidence_score=-0.2), paper=_fake_paper(), batch_id=1
        )
        self.assertEqual(kwargs["confidence_score"], 0.0)

    def test_missing_confidence_defaults_to_zero(self):
        extracted = _extracted()
        extracted.confidence_score = None  # type: ignore[assignment]
        kwargs = build_question_kwargs(extracted, paper=_fake_paper(), batch_id=1)
        self.assertEqual(kwargs["confidence_score"], 0.0)

    def test_subject_and_chapter_pass_through_unmodified(self):
        kwargs = build_question_kwargs(
            _extracted(subject="Chemistry", chapter="Thermodynamics"),
            paper=_fake_paper(),
            batch_id=1,
        )
        self.assertEqual(kwargs["category"], "Chemistry")
        self.assertEqual(kwargs["topic"], "Thermodynamics")

    def test_null_subject_or_chapter_passes_through_as_null(self):
        """This function never invents a value when upstream already
        nulled an unapproved subject/chapter -- it just carries None
        through, it does not substitute anything."""
        kwargs = build_question_kwargs(
            _extracted(subject=None, chapter=None), paper=_fake_paper(), batch_id=1
        )
        self.assertIsNone(kwargs["category"])
        self.assertIsNone(kwargs["topic"])

    def test_tags_mark_source_as_paper_ocr(self):
        kwargs = build_question_kwargs(_extracted(), paper=_fake_paper(), batch_id=1)
        self.assertIn("source:paper_ocr", kwargs["tags"])

    def test_needs_review_and_has_diagram_flags_become_tags(self):
        kwargs = build_question_kwargs(
            _extracted(needs_review=True, has_diagram=True),
            paper=_fake_paper(),
            batch_id=1,
        )
        self.assertIn("needs_review", kwargs["tags"])
        self.assertIn("has_diagram", kwargs["tags"])

    def test_clean_extraction_has_no_review_or_diagram_tags(self):
        kwargs = build_question_kwargs(
            _extracted(needs_review=False, has_diagram=False),
            paper=_fake_paper(),
            batch_id=1,
        )
        self.assertNotIn("needs_review", kwargs["tags"])
        self.assertNotIn("has_diagram", kwargs["tags"])

    def test_provenance_links_to_paper_and_batch(self):
        paper = _fake_paper(id=99, owner_id=5, organization_id=2)
        kwargs = build_question_kwargs(_extracted(), paper=paper, batch_id=123)
        self.assertEqual(kwargs["paper_source_id"], 99)
        self.assertEqual(kwargs["generation_batch_id"], 123)
        self.assertEqual(kwargs["owner_id"], 5)
        self.assertEqual(kwargs["organization_id"], 2)

    def test_never_linked_to_a_quiz_at_creation(self):
        kwargs = build_question_kwargs(_extracted(), paper=_fake_paper(), batch_id=1)
        self.assertIsNone(kwargs["quiz_id"])

    def test_text_preserved_verbatim(self):
        text = "A question with weird   spacing and CAPS."
        kwargs = build_question_kwargs(
            _extracted(question_text=text), paper=_fake_paper(), batch_id=1
        )
        self.assertEqual(kwargs["text"], text)


class QuestionSignatureTests(unittest.TestCase):
    def test_same_text_different_case_and_whitespace_hashes_equal(self):
        a = question_signature("What is  the SI unit of force?")
        b = question_signature("what is the si unit of force?  ")
        self.assertEqual(a, b)

    def test_genuinely_different_text_hashes_differ(self):
        a = question_signature("What is the SI unit of force?")
        b = question_signature("What is the SI unit of energy?")
        self.assertNotEqual(a, b)


class IsDuplicateTests(unittest.TestCase):
    def test_matches_by_identical_normalized_text(self):
        existing = ExistingQuestionKeys(
            signatures={question_signature("What is the SI unit of force?")},
            numbers=set(),
        )
        extracted = _extracted(question_text="what is the si unit of force?", question_number=None)
        self.assertTrue(is_duplicate(extracted, existing))

    def test_matches_by_question_number_even_with_different_wording(self):
        existing = ExistingQuestionKeys(signatures=set(), numbers={("Physics", 5)})
        extracted = _extracted(question_number=5, question_text="Totally different transcription this run.")
        self.assertTrue(is_duplicate(extracted, existing))

    def test_zero_question_number_never_matches(self):
        existing = ExistingQuestionKeys(signatures=set(), numbers={("Physics", 0)})
        extracted = _extracted(question_number=0, question_text="Some unrelated text.")
        self.assertFalse(is_duplicate(extracted, existing))

    def test_none_question_number_never_matches(self):
        existing = ExistingQuestionKeys(signatures=set(), numbers=set())
        extracted = _extracted(question_number=None, question_text="Some unrelated text.")
        self.assertFalse(is_duplicate(extracted, existing))

    def test_distinct_question_is_not_a_duplicate(self):
        existing = ExistingQuestionKeys(
            signatures={question_signature("Some other question entirely.")},
            numbers={("Physics", 1), ("Physics", 2), ("Physics", 3)},
        )
        extracted = _extracted(question_number=99, question_text="A brand new question.")
        self.assertFalse(is_duplicate(extracted, existing))


class CrossSubjectDuplicateRegressionTests(unittest.TestCase):
    """Regression test for a real bug found against an actual JEE
    Advanced 2025 Paper 1 PDF (combined Math+Physics+Chemistry, 48
    questions total, already fetched through this app's own pipeline).
    Each subject numbers its own questions 1-16 independently -- Math's
    Q.1, Physics's Q.1, and Chemistry's Q.1 are three completely
    unrelated questions that happen to share a number.

    Before this fix, is_duplicate() keyed solely on bare question_number,
    so persisting Math's 16 questions first caused every one of
    Physics's and Chemistry's Q.1-Q.16 to be wrongly treated as an
    already-persisted duplicate and silently skipped -- losing 32 of 48
    real questions on ingestion of this exact paper, with no error raised
    and nothing in PersistResult.chunk_errors to reveal it (skipped
    duplicates are indistinguishable from genuine re-parse duplicates in
    the result summary). Category: duplicate-detection problem.
    """

    def test_same_number_different_subject_is_not_a_duplicate(self):
        existing = ExistingQuestionKeys(signatures=set(), numbers={("Mathematics", 1)})
        physics_q1 = _extracted(
            subject="Physics",
            question_number=1,
            question_text="The center of a disk of radius r attached to a spring inside a ring...",
        )
        self.assertFalse(is_duplicate(physics_q1, existing))

    def test_same_number_same_subject_is_still_a_duplicate(self):
        """The fix must not weaken the original, correct case -- a
        genuine re-parse of the same subject's same question number must
        still be caught, just as it was before this change."""
        existing = ExistingQuestionKeys(signatures=set(), numbers={("Mathematics", 1)})
        reworded = _extracted(
            subject="Mathematics",
            question_number=1,
            question_text="A slightly differently transcribed version of the same question.",
        )
        self.assertTrue(is_duplicate(reworded, existing))

    def test_three_subjects_each_numbered_one_to_sixteen_all_persist(self):
        """End-to-end simulation of the real paper's shape: three
        subjects' worth of Q.1 must all be creatable in the same run --
        none may be treated as a duplicate of another."""
        existing = ExistingQuestionKeys()
        for subject in ("Mathematics", "Physics", "Chemistry"):
            q = _extracted(
                subject=subject,
                question_number=1,
                question_text=f"{subject} question one -- unique text per subject.",
            )
            self.assertFalse(
                is_duplicate(q, existing),
                f"{subject}'s Q.1 was wrongly treated as a duplicate of an earlier subject's Q.1",
            )
            existing.signatures.add(question_signature(q.question_text))
            existing.numbers.add((q.subject, q.question_number))


class LoadExistingKeysTests(unittest.IsolatedAsyncioTestCase):
    """Exercises _load_existing_keys against a mocked AsyncSession --
    confirms the SQL-adjacent plumbing actually threads Question.category
    (subject) through into the numbers key, not just the pure is_duplicate
    logic above."""

    async def test_numbers_are_scoped_by_subject_from_the_db_rows(self):
        db = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [
            ("Math question text", 1, "Mathematics"),
            ("Physics question text", 1, "Physics"),
            ("Chemistry question text", 1, "Chemistry"),
        ]
        db.execute = AsyncMock(return_value=execute_result)

        keys = await _load_existing_keys(db, paper_id=1)

        self.assertEqual(
            keys.numbers,
            {("Mathematics", 1), ("Physics", 1), ("Chemistry", 1)},
        )

    async def test_zero_or_null_order_index_never_becomes_a_key(self):
        db = AsyncMock()
        execute_result = MagicMock()
        execute_result.all.return_value = [
            ("Unnumbered question", 0, "Physics"),
            ("Another unnumbered question", None, "Physics"),
        ]
        db.execute = AsyncMock(return_value=execute_result)

        keys = await _load_existing_keys(db, paper_id=1)

        self.assertEqual(keys.numbers, set())


class PersistParsedPaperGuardRailTests(unittest.IsolatedAsyncioTestCase):
    """Exercises persist_parsed_paper's validation against a mocked
    AsyncSession (db.get mocked) -- these guard rails must fire before
    any chunk is read or any Gemini call is attempted, so no real
    session/connection is needed to test them."""

    async def test_rejects_paper_not_yet_fetched(self):
        paper = _fake_paper(status="discovered", exam_id=1)
        db = AsyncMock()
        db.get = AsyncMock(return_value=paper)

        with self.assertRaises(PaperParserError):
            await persist_parsed_paper(db, 42)

    async def test_rejects_paper_with_no_owner(self):
        paper = _fake_paper(status="fetched", exam_id=1, owner_id=None)
        exam = SimpleNamespace(id=1, name="NEET 2023")
        db = AsyncMock()
        db.get = AsyncMock(side_effect=[paper, exam])

        with self.assertRaises(PaperParserError):
            await persist_parsed_paper(db, 42)

    async def test_rejects_when_paper_not_found(self):
        db = AsyncMock()
        db.get = AsyncMock(return_value=None)

        with self.assertRaises(PaperParserError):
            await persist_parsed_paper(db, 999)


if __name__ == "__main__":
    unittest.main()
