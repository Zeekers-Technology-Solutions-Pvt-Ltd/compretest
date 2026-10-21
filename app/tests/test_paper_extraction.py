"""Tests for app/services/paper_extraction.py using a mocked Gemini call
-- no network / GEMINI_API_KEY required, same convention as
tests/test_syllabus_parser.py (deterministic paths only, AI call
monkeypatched out).

Covers:
    - a clean extraction happy path (allowed subject/chapter both match)
    - rule 2/3/4/5: a subject/chapter the model invents (not in the
      allowed lists) is nulled out and needs_review forced true, even
      though the model "returned" it
    - rule 6: incomplete/uncertain output (missing options) is forced
      needs_review=True regardless of what the model claimed
    - page-info backfill from the chunk when the model didn't supply it
    - total-failure path (mocked Gemini raising) surfaces as
      PaperExtractionError, not a bare exception
    - an empty chunk is rejected before any Gemini call is attempted
"""
import unittest
from unittest.mock import patch

from app.schemas.paper_extraction import ExtractedQuestionsResponse
from app.services.paper_extraction import (
    PaperExtractionError,
    extract_questions_from_chunk,
)
from app.services.paper_parser import ParsedChunk

ALLOWED_SUBJECTS = ["Physics", "Chemistry", "Biology"]
ALLOWED_CHAPTERS = ["Laws of Motion", "Thermodynamics", "Genetics"]


def _sample_chunk(**overrides) -> ParsedChunk:
    defaults = dict(
        index=0,
        text=(
            "1. A body of mass 2kg moves under a constant force. What is "
            "true about its acceleration?\n"
            "(A) It is zero\n(B) It is constant\n(C) It varies\n(D) Undefined\n"
        ),
        start_page=3,
        end_page=3,
        approx_question_count=1,
    )
    defaults.update(overrides)
    return ParsedChunk(**defaults)


class ExtractQuestionsFromChunkTests(unittest.IsolatedAsyncioTestCase):
    async def test_happy_path_clean_extraction(self):
        """A well-formed, fully-matching model response passes through
        with needs_review flipped to False (no incompleteness detected)."""
        mocked_response = ExtractedQuestionsResponse.model_validate(
            {
                "questions": [
                    {
                        "question_number": 1,
                        "question_text": (
                            "A body of mass 2kg moves under a constant "
                            "force. What is true about its acceleration?"
                        ),
                        "options": [
                            {"key": "A", "text": "It is zero"},
                            {"key": "B", "text": "It is constant"},
                            {"key": "C", "text": "It varies"},
                            {"key": "D", "text": "Undefined"},
                        ],
                        "subject": "Physics",
                        "chapter": "Laws of Motion",
                        "difficulty": "medium",
                        "confidence_score": 0.92,
                        "needs_review": False,
                        "has_diagram": False,
                        "source_page_start": 3,
                        "source_page_end": 3,
                    }
                ]
            }
        )

        with patch(
            "app.services.paper_extraction._call_gemini_sync",
            return_value=mocked_response,
        ) as mock_call:
            result = await extract_questions_from_chunk(
                _sample_chunk(),
                exam_name="NEET 2023",
                allowed_subjects=ALLOWED_SUBJECTS,
                allowed_chapters=ALLOWED_CHAPTERS,
            )

        mock_call.assert_called_once()
        self.assertEqual(len(result.questions), 1)
        q = result.questions[0]
        self.assertEqual(q.subject, "Physics")
        self.assertEqual(q.chapter, "Laws of Motion")
        self.assertEqual(len(q.options), 4)
        self.assertFalse(q.needs_review)
        self.assertEqual(q.source_page_start, 3)
        self.assertEqual(q.source_page_end, 3)
        # Option ordering must be preserved exactly as given.
        self.assertEqual([o.key for o in q.options], ["A", "B", "C", "D"])
        # No answer/correctness field exists anywhere on the model.
        self.assertFalse(hasattr(q, "correct_option"))
        self.assertFalse(hasattr(q, "answer"))

    async def test_invented_subject_is_nulled_and_flagged(self):
        """Model returns a subject NOT in the allowed list -- must never
        pass through verbatim (rules 2 and 4)."""
        mocked_response = ExtractedQuestionsResponse.model_validate(
            {
                "questions": [
                    {
                        "question_number": 1,
                        "question_text": "Some question text here.",
                        "options": [
                            {"key": "A", "text": "opt a"},
                            {"key": "B", "text": "opt b"},
                        ],
                        "subject": "Astrophysics",  # not in allowed list
                        "chapter": "Laws of Motion",
                        "difficulty": "hard",
                        "confidence_score": 0.8,
                        "needs_review": False,  # model claims confidence
                        "has_diagram": False,
                    }
                ]
            }
        )

        with patch(
            "app.services.paper_extraction._call_gemini_sync",
            return_value=mocked_response,
        ):
            result = await extract_questions_from_chunk(
                _sample_chunk(),
                exam_name="NEET 2023",
                allowed_subjects=ALLOWED_SUBJECTS,
                allowed_chapters=ALLOWED_CHAPTERS,
            )

        q = result.questions[0]
        self.assertIsNone(q.subject)
        self.assertEqual(q.chapter, "Laws of Motion")
        # Even though the model said needs_review=False, our own
        # validation must override that once subject was nulled.
        self.assertTrue(q.needs_review)

    async def test_invented_chapter_is_nulled_and_flagged(self):
        """Same as above but for chapter (rules 3 and 5)."""
        mocked_response = ExtractedQuestionsResponse.model_validate(
            {
                "questions": [
                    {
                        "question_number": 2,
                        "question_text": "Another question.",
                        "options": [
                            {"key": "A", "text": "x"},
                            {"key": "B", "text": "y"},
                        ],
                        "subject": "Chemistry",
                        "chapter": "Organic Nomenclature",  # not allowed
                        "difficulty": "easy",
                        "confidence_score": 0.7,
                        "needs_review": False,
                    }
                ]
            }
        )

        with patch(
            "app.services.paper_extraction._call_gemini_sync",
            return_value=mocked_response,
        ):
            result = await extract_questions_from_chunk(
                _sample_chunk(),
                exam_name="NEET 2023",
                allowed_subjects=ALLOWED_SUBJECTS,
                allowed_chapters=ALLOWED_CHAPTERS,
            )

        q = result.questions[0]
        self.assertEqual(q.subject, "Chemistry")
        self.assertIsNone(q.chapter)
        self.assertTrue(q.needs_review)

    async def test_incomplete_question_forces_needs_review(self):
        """No options at all -- model_validator on ExtractedQuestion must
        force needs_review=True regardless of the model's own claim."""
        mocked_response = ExtractedQuestionsResponse.model_validate(
            {
                "questions": [
                    {
                        "question_number": 3,
                        "question_text": "A question with missing options.",
                        "options": [],
                        "subject": "Biology",
                        "chapter": "Genetics",
                        "difficulty": "easy",
                        "confidence_score": 0.95,
                        "needs_review": False,
                    }
                ]
            }
        )

        with patch(
            "app.services.paper_extraction._call_gemini_sync",
            return_value=mocked_response,
        ):
            result = await extract_questions_from_chunk(
                _sample_chunk(),
                exam_name="NEET 2023",
                allowed_subjects=ALLOWED_SUBJECTS,
                allowed_chapters=ALLOWED_CHAPTERS,
            )

        self.assertTrue(result.questions[0].needs_review)

    async def test_missing_page_info_is_backfilled_from_chunk(self):
        """Model omits source_page_start/end -- they're filled in from the
        ParsedChunk's own (already-known, non-invented) page range."""
        mocked_response = ExtractedQuestionsResponse.model_validate(
            {
                "questions": [
                    {
                        "question_number": 1,
                        "question_text": "Question with no page info from the model.",
                        "options": [
                            {"key": "A", "text": "a"},
                            {"key": "B", "text": "b"},
                        ],
                        "subject": "Physics",
                        "chapter": "Thermodynamics",
                        "difficulty": "medium",
                        "confidence_score": 0.6,
                    }
                ]
            }
        )

        chunk = _sample_chunk(start_page=7, end_page=9)

        with patch(
            "app.services.paper_extraction._call_gemini_sync",
            return_value=mocked_response,
        ):
            result = await extract_questions_from_chunk(
                chunk,
                exam_name="JEE 2024",
                allowed_subjects=ALLOWED_SUBJECTS,
                allowed_chapters=ALLOWED_CHAPTERS,
            )

        q = result.questions[0]
        self.assertEqual(q.source_page_start, 7)
        self.assertEqual(q.source_page_end, 9)

    async def test_total_failure_raises_paper_extraction_error(self):
        """A mocked Gemini call that blows up entirely must surface as
        PaperExtractionError, not leak the raw exception type."""
        with patch(
            "app.services.paper_extraction._call_gemini_sync",
            side_effect=RuntimeError("network exploded"),
        ):
            with self.assertRaises(PaperExtractionError):
                await extract_questions_from_chunk(
                    _sample_chunk(),
                    exam_name="NEET 2023",
                    allowed_subjects=ALLOWED_SUBJECTS,
                    allowed_chapters=ALLOWED_CHAPTERS,
                )

    async def test_empty_chunk_rejected_without_calling_gemini(self):
        empty_chunk = _sample_chunk(text="   \n  ")
        with patch(
            "app.services.paper_extraction._call_gemini_sync"
        ) as mock_call:
            with self.assertRaises(PaperExtractionError):
                await extract_questions_from_chunk(
                    empty_chunk,
                    exam_name="NEET 2023",
                    allowed_subjects=ALLOWED_SUBJECTS,
                    allowed_chapters=ALLOWED_CHAPTERS,
                )
        mock_call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
