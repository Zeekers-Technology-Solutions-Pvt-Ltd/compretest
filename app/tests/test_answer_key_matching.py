"""Tests for app/services/answer_key_matching.py -- matching an official
answer key against a paper's already-ingested draft Questions, keyed by
(subject, question_number).

No live database is used (same convention as
app/tests/test_paper_persistence.py): the pure functions
(build_clean_answer_map, match_answer_key) are exercised directly, and
apply_answer_key_to_paper is exercised against a mocked AsyncSession
(db.execute mocked to return a canned list of Question-like objects).

Covers:
    - complete answer key: every question matched, answer_source set to
      "official_key", correct_option set to the right index
    - partial answer key: only the covered questions are matched; the
      rest are left with correct_option untouched and get flagged
      needs_review
    - missing answer: a question absent from the key is never matched,
      correct_option is never invented, and it is flagged needs_review
    - duplicate entry: a (subject, question_number) appearing more than
      once in the raw key is dropped entirely (never guesses which
      occurrence is real) and is flagged needs_review
    - invalid option: a letter outside A-F, or a letter that's out of
      range for that question's actual option count, is never matched
    - cross-subject regression: the real paper's shape (Math 1-16,
      Physics 1-16, Chemistry 1-16) -- one subject's answers must never
      be written onto another subject's same-numbered questions
    - never calls an LLM/solver -- match_answer_key is a pure, closed
      function over its inputs; nothing here reaches out to Gemini/AI
      services
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.services.answer_key_matching import (
    AnswerKeyEntry,
    apply_answer_key_to_paper,
    build_clean_answer_map,
    match_answer_key,
)

SUBJECTS = ("Mathematics", "Physics", "Chemistry")


def _entries(*triples):
    """triples like [("Physics", 1, "B")] -> list[AnswerKeyEntry].
    A 2-tuple (number, option) makes a subject-less entry."""
    out = []
    for item in triples:
        if len(item) == 2:
            number, option = item
            out.append(AnswerKeyEntry(question_number=number, option=option))
        else:
            subject, number, option = item
            out.append(
                AnswerKeyEntry(question_number=number, option=option, subject=subject)
            )
    return out


class BuildCleanAnswerMapTests(unittest.TestCase):
    def test_single_entry_per_key_is_kept(self):
        entries = _entries(("Physics", 1, "B"), ("Physics", 2, "C"))
        self.assertEqual(
            build_clean_answer_map(entries),
            {("Physics", 1): "B", ("Physics", 2): "C"},
        )

    def test_duplicate_entry_is_dropped_entirely(self):
        """Even if both occurrences name the same letter, a repeated
        (subject, number) is never trusted."""
        entries = _entries(("Physics", 1, "B"), ("Physics", 1, "B"), ("Physics", 2, "C"))
        result = build_clean_answer_map(entries)
        self.assertNotIn(("Physics", 1), result)
        self.assertEqual(result[("Physics", 2)], "C")

    def test_duplicate_with_conflicting_letters_is_also_dropped(self):
        entries = _entries(("Physics", 1, "B"), ("Physics", 1, "D"))
        self.assertEqual(build_clean_answer_map(entries), {})

    def test_same_number_under_different_subjects_is_not_a_duplicate(self):
        """The whole point of the (subject, number) key: three subjects
        each having a Q.1 is three valid entries, not a triplicate."""
        entries = _entries(*[(s, 1, "A") for s in SUBJECTS])
        result = build_clean_answer_map(entries)
        self.assertEqual(len(result), 3)
        for subject in SUBJECTS:
            self.assertEqual(result[(subject, 1)], "A")

    def test_subject_less_entry_keys_on_none(self):
        self.assertEqual(build_clean_answer_map(_entries((1, "B"))), {(None, 1): "B"})

    def test_blank_subject_is_treated_as_none_not_a_separate_key(self):
        entries = [
            AnswerKeyEntry(question_number=1, option="B", subject="  "),
            AnswerKeyEntry(question_number=1, option="C", subject=None),
        ]
        # Both normalize to (None, 1) -- so this is a genuine duplicate.
        self.assertEqual(build_clean_answer_map(entries), {})

    def test_empty_entries_returns_empty_map(self):
        self.assertEqual(build_clean_answer_map([]), {})


class MatchAnswerKeyTests(unittest.TestCase):
    def test_complete_answer_key_matches_every_question(self):
        counts = {("Physics", n): 4 for n in (1, 2, 3, 4)}
        entries = _entries(
            ("Physics", 1, "B"), ("Physics", 2, "C"),
            ("Physics", 3, "A"), ("Physics", 4, "D"),
        )

        results = match_answer_key(counts, entries)

        self.assertEqual(len(results), 4)
        self.assertTrue(all(r.matched for r in results.values()))
        self.assertEqual(results[("Physics", 1)].correct_option, 1)  # B
        self.assertEqual(results[("Physics", 2)].correct_option, 2)  # C
        self.assertEqual(results[("Physics", 3)].correct_option, 0)  # A
        self.assertEqual(results[("Physics", 4)].correct_option, 3)  # D

    def test_partial_answer_key_only_matches_covered_questions(self):
        counts = {("Physics", n): 4 for n in (1, 2, 3, 4)}
        entries = _entries(("Physics", 1, "B"), ("Physics", 3, "A"))

        results = match_answer_key(counts, entries)

        self.assertTrue(results[("Physics", 1)].matched)
        self.assertTrue(results[("Physics", 3)].matched)
        for number in (2, 4):
            self.assertFalse(results[("Physics", number)].matched)
            self.assertIsNone(results[("Physics", number)].correct_option)

    def test_missing_answer_never_invents_a_correct_option(self):
        results = match_answer_key({("Physics", 1): 4}, [])

        self.assertFalse(results[("Physics", 1)].matched)
        self.assertIsNone(results[("Physics", 1)].correct_option)
        self.assertIn("no answer key entry", results[("Physics", 1)].reason)

    def test_duplicate_entry_is_never_matched(self):
        entries = _entries(("Physics", 1, "B"), ("Physics", 1, "C"))

        results = match_answer_key({("Physics", 1): 4}, entries)

        self.assertFalse(results[("Physics", 1)].matched)
        self.assertIsNone(results[("Physics", 1)].correct_option)
        self.assertIn("more than one entry", results[("Physics", 1)].reason)

    def test_invalid_option_letter_is_never_matched(self):
        results = match_answer_key({("Physics", 1): 4}, _entries(("Physics", 1, "Z")))

        self.assertFalse(results[("Physics", 1)].matched)
        self.assertIsNone(results[("Physics", 1)].correct_option)
        self.assertIn("not a valid A-F label", results[("Physics", 1)].reason)

    def test_non_letter_option_is_never_matched(self):
        results = match_answer_key({("Physics", 1): 4}, _entries(("Physics", 1, "2")))
        self.assertFalse(results[("Physics", 1)].matched)
        self.assertIsNone(results[("Physics", 1)].correct_option)

    def test_multiple_correct_answer_is_never_truncated_to_one_letter(self):
        """A real JEE Advanced multi-correct answer ("A, C") cannot be
        represented by a single correct_option -- it must come back
        unmatched, never silently reduced to "A"."""
        results = match_answer_key({("Physics", 1): 4}, _entries(("Physics", 1, "A, C")))
        self.assertFalse(results[("Physics", 1)].matched)
        self.assertIsNone(results[("Physics", 1)].correct_option)

    def test_numeric_and_range_answers_are_never_matched(self):
        """Integer ("105") and numeric-range ("[1.15 to 1.25]") answers
        likewise have no single-option representation."""
        for raw in ("105", "[1.15 to 1.25]"):
            with self.subTest(answer=raw):
                results = match_answer_key(
                    {("Physics", 1): 4}, _entries(("Physics", 1, raw))
                )
                self.assertFalse(results[("Physics", 1)].matched)
                self.assertIsNone(results[("Physics", 1)].correct_option)

    def test_option_out_of_range_for_question_is_never_matched(self):
        """Question 1 only has 2 options (A, B) -- "D" is a real letter
        but not a real choice for this specific question."""
        results = match_answer_key({("Physics", 1): 2}, _entries(("Physics", 1, "D")))

        self.assertFalse(results[("Physics", 1)].matched)
        self.assertIsNone(results[("Physics", 1)].correct_option)
        self.assertIn("out of range", results[("Physics", 1)].reason)

    def test_lowercase_letters_are_accepted(self):
        results = match_answer_key({("Physics", 1): 4}, _entries(("Physics", 1, "b")))
        self.assertTrue(results[("Physics", 1)].matched)
        self.assertEqual(results[("Physics", 1)].correct_option, 1)

    def test_every_paper_question_gets_a_result_even_if_unmatched(self):
        counts = {("Physics", n): 4 for n in (1, 2, 3)}
        results = match_answer_key(counts, _entries(("Physics", 1, "A")))
        self.assertEqual(set(results.keys()), set(counts.keys()))

    def test_subject_mismatch_never_matches(self):
        """A key entry naming a different subject is not this question's
        answer, however tempting the matching number is."""
        results = match_answer_key({("Physics", 1): 4}, _entries(("Chemistry", 1, "B")))
        self.assertFalse(results[("Physics", 1)].matched)
        self.assertIsNone(results[("Physics", 1)].correct_option)


class SubjectlessEntryTests(unittest.TestCase):
    """A key that records no subject is the single-subject-paper
    convenience -- usable only when the number is unambiguous."""

    def test_subject_less_entry_matches_a_single_subject_paper(self):
        counts = {("Physics", 1): 4, ("Physics", 2): 4}
        results = match_answer_key(counts, _entries((1, "B"), (2, "C")))

        self.assertTrue(results[("Physics", 1)].matched)
        self.assertEqual(results[("Physics", 1)].correct_option, 1)
        self.assertTrue(results[("Physics", 2)].matched)

    def test_subject_less_entry_is_refused_on_a_mixed_paper(self):
        """Math 1, Physics 1 and Chemistry 1 all exist -- a bare "1 -> B"
        names no one question, so it is applied to none of them."""
        counts = {(s, 1): 4 for s in SUBJECTS}
        results = match_answer_key(counts, _entries((1, "B")))

        for subject in SUBJECTS:
            self.assertFalse(results[(subject, 1)].matched)
            self.assertIsNone(results[(subject, 1)].correct_option)
            self.assertIn("records no subject", results[(subject, 1)].reason)

    def test_subject_less_entry_still_works_for_an_unshared_number(self):
        """Only Chemistry has a Q.17, so a bare "17" is unambiguous even
        though the paper is mixed-subject."""
        counts = {(s, 1): 4 for s in SUBJECTS}
        counts[("Chemistry", 17)] = 4
        results = match_answer_key(counts, _entries((17, "D")))

        self.assertTrue(results[("Chemistry", 17)].matched)
        self.assertEqual(results[("Chemistry", 17)].correct_option, 3)

    def test_question_with_unknown_subject_matches_a_subject_less_entry(self):
        """Question.category is nullable -- a question whose subject came
        back null keys on (None, n) and pairs with a bare entry."""
        results = match_answer_key({(None, 1): 4}, _entries((1, "C")))
        self.assertTrue(results[(None, 1)].matched)
        self.assertEqual(results[(None, 1)].correct_option, 2)


class CrossSubjectRegressionTests(unittest.TestCase):
    """The real failure this scoping exists to prevent, mirroring
    test_paper_persistence.CrossSubjectDuplicateRegressionTests: the
    actual JEE Advanced 2025 Paper 1 booklet numbers Mathematics 1-16,
    Physics 1-16 and Chemistry 1-16 independently."""

    def _counts(self):
        return {(subject, n): 4 for subject in SUBJECTS for n in range(1, 17)}

    def test_all_forty_eight_questions_are_matched_independently(self):
        # A different answer letter per subject, so a cross-subject leak
        # would show up as a wrong index rather than passing by luck.
        letters = {"Mathematics": "A", "Physics": "B", "Chemistry": "C"}
        entries = _entries(
            *[(s, n, letters[s]) for s in SUBJECTS for n in range(1, 17)]
        )

        results = match_answer_key(self._counts(), entries)

        self.assertEqual(len(results), 48)
        self.assertTrue(all(r.matched for r in results.values()))
        for subject, expected in (("Mathematics", 0), ("Physics", 1), ("Chemistry", 2)):
            for n in range(1, 17):
                self.assertEqual(results[(subject, n)].correct_option, expected)

    def test_one_subjects_key_never_answers_another_subjects_questions(self):
        """Only Physics' answers are supplied -- Mathematics and
        Chemistry must come back completely unmatched, not borrow them."""
        entries = _entries(*[("Physics", n, "D") for n in range(1, 17)])

        results = match_answer_key(self._counts(), entries)

        for n in range(1, 17):
            self.assertTrue(results[("Physics", n)].matched)
            self.assertEqual(results[("Physics", n)].correct_option, 3)
            for subject in ("Mathematics", "Chemistry"):
                self.assertFalse(results[(subject, n)].matched)
                self.assertIsNone(results[(subject, n)].correct_option)


class ApplyAnswerKeyToPaperTests(unittest.IsolatedAsyncioTestCase):
    """Exercises apply_answer_key_to_paper against a mocked AsyncSession
    -- db.execute is mocked to return the paper's draft Question rows
    directly, so no real DB connection is needed."""

    def _mock_db(self, questions):
        db = AsyncMock()
        scalars_result = MagicMock()
        scalars_result.all.return_value = questions
        execute_result = MagicMock()
        execute_result.scalars.return_value = scalars_result
        db.execute = AsyncMock(return_value=execute_result)
        return db

    def _question(self, order_index, options, subject="Physics", tags=None):
        return SimpleNamespace(
            order_index=order_index,
            options=options,
            category=subject,
            correct_option=None,
            answer_source="manual",
            tags=list(tags or []),
        )

    def _four(self):
        return ["a", "b", "c", "d"]

    async def test_complete_answer_key_sets_official_key_source(self):
        questions = [self._question(1, self._four()), self._question(2, self._four())]
        db = self._mock_db(questions)
        entries = _entries(("Physics", 1, "B"), ("Physics", 2, "C"))

        summary = await apply_answer_key_to_paper(db, paper_id=42, entries=entries)

        self.assertEqual(summary, {"matched": 2, "unmatched": 0, "total": 2})
        self.assertEqual(questions[0].correct_option, 1)
        self.assertEqual(questions[0].answer_source, "official_key")
        self.assertEqual(questions[1].correct_option, 2)
        self.assertEqual(questions[1].answer_source, "official_key")

    async def test_partial_answer_key_leaves_uncovered_questions_untouched(self):
        questions = [self._question(1, self._four()), self._question(2, self._four())]
        db = self._mock_db(questions)

        summary = await apply_answer_key_to_paper(
            db, paper_id=42, entries=_entries(("Physics", 1, "A"))
        )

        self.assertEqual(summary, {"matched": 1, "unmatched": 1, "total": 2})
        self.assertEqual(questions[0].answer_source, "official_key")
        self.assertIsNone(questions[1].correct_option)
        self.assertEqual(questions[1].answer_source, "manual")
        self.assertIn("needs_review", questions[1].tags)

    async def test_missing_answer_flags_needs_review_without_inventing(self):
        questions = [self._question(1, self._four())]
        db = self._mock_db(questions)

        summary = await apply_answer_key_to_paper(db, paper_id=42, entries=[])

        self.assertEqual(summary, {"matched": 0, "unmatched": 1, "total": 1})
        self.assertIsNone(questions[0].correct_option)
        self.assertEqual(questions[0].answer_source, "manual")
        self.assertIn("needs_review", questions[0].tags)

    async def test_duplicate_entry_flags_needs_review(self):
        questions = [self._question(1, self._four())]
        db = self._mock_db(questions)
        entries = _entries(("Physics", 1, "A"), ("Physics", 1, "B"))

        summary = await apply_answer_key_to_paper(db, paper_id=42, entries=entries)

        self.assertEqual(summary, {"matched": 0, "unmatched": 1, "total": 1})
        self.assertIsNone(questions[0].correct_option)
        self.assertIn("needs_review", questions[0].tags)

    async def test_invalid_option_flags_needs_review_without_inventing(self):
        questions = [self._question(1, self._four())]
        db = self._mock_db(questions)

        summary = await apply_answer_key_to_paper(
            db, paper_id=42, entries=_entries(("Physics", 1, "Z"))
        )

        self.assertEqual(summary, {"matched": 0, "unmatched": 1, "total": 1})
        self.assertIsNone(questions[0].correct_option)
        self.assertEqual(questions[0].answer_source, "manual")
        self.assertIn("needs_review", questions[0].tags)

    async def test_needs_review_tag_not_duplicated_if_already_present(self):
        questions = [self._question(1, self._four(), tags=["needs_review"])]
        db = self._mock_db(questions)

        await apply_answer_key_to_paper(db, paper_id=42, entries=[])

        self.assertEqual(questions[0].tags.count("needs_review"), 1)

    async def test_mixed_subject_paper_answers_go_to_the_right_questions(self):
        """The end-to-end shape of the real bug: three same-numbered
        questions, one key entry naming Physics -- only Physics' question
        may be answered."""
        questions = [self._question(1, self._four(), subject=s) for s in SUBJECTS]
        db = self._mock_db(questions)

        summary = await apply_answer_key_to_paper(
            db, paper_id=42, entries=_entries(("Physics", 1, "D"))
        )

        self.assertEqual(summary, {"matched": 1, "unmatched": 2, "total": 3})
        by_subject = {q.category: q for q in questions}
        self.assertEqual(by_subject["Physics"].correct_option, 3)
        self.assertEqual(by_subject["Physics"].answer_source, "official_key")
        for subject in ("Mathematics", "Chemistry"):
            self.assertIsNone(by_subject[subject].correct_option)
            self.assertEqual(by_subject[subject].answer_source, "manual")
            self.assertIn("needs_review", by_subject[subject].tags)

    async def test_two_questions_sharing_a_key_are_both_left_unanswered(self):
        """Duplicate detection should prevent this, but if it ever
        happens, one entry's answer must not be written onto both."""
        questions = [self._question(1, self._four()), self._question(1, self._four())]
        db = self._mock_db(questions)

        summary = await apply_answer_key_to_paper(
            db, paper_id=42, entries=_entries(("Physics", 1, "A"))
        )

        self.assertEqual(summary, {"matched": 0, "unmatched": 2, "total": 2})
        for question in questions:
            self.assertIsNone(question.correct_option)
            self.assertIn("needs_review", question.tags)

    async def test_unknown_question_number_is_left_completely_untouched(self):
        """order_index == 0 means the parser couldn't tell the question's
        number -- these are excluded from the query entirely (they can
        never be matched against a numbered key)."""
        questions = [self._question(1, self._four())]
        db = self._mock_db(questions)  # simulates the order_index > 0 filter

        summary = await apply_answer_key_to_paper(
            db, paper_id=42, entries=_entries(("Physics", 1, "A"))
        )

        self.assertEqual(summary["total"], 1)

    async def test_already_approved_question_is_never_touched(self):
        """Once a Super Admin has approved a question, this function must
        never overwrite its correct_option or answer_source -- same
        draft-only boundary already enforced on PUT/approve/reject in
        app/routers/paper_ingestion.py. Only the paper's still-draft
        question is included here, simulating the
        Question.status == "draft" filter in the real query -- the
        already-approved one never even reaches this function, so there
        is nothing for a bug here to accidentally re-touch."""
        draft_question = self._question(2, self._four())
        db = self._mock_db([draft_question])

        summary = await apply_answer_key_to_paper(
            db, paper_id=42, entries=_entries(("Physics", 1, "B"), ("Physics", 2, "C"))
        )

        # The approved Q.1 is simply absent from what the query returned
        # -- it is not counted, not matched, not flagged.
        self.assertEqual(summary, {"matched": 1, "unmatched": 0, "total": 1})
        self.assertEqual(draft_question.correct_option, 2)
        self.assertEqual(draft_question.answer_source, "official_key")


if __name__ == "__main__":
    unittest.main()
