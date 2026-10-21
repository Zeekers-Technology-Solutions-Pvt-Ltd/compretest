"""Imports a NEETprep test (fetched via scripts/client.py +
scripts/extractor.py) into this app's own Quiz/Question tables --
same "adapter fetches, this module maps + persists" split, and the same
idempotent external_source/external_id upsert convention, as
app/services/mpcashews_import.py.

Deliberately NOT wired into app/services/exam_sources/ (that package is
only for verifying official-source PDF URLs exist -- see its own base.py
"DO NOT BUILD A UNIVERSAL SCRAPER" warning); this is a live third-party
question-bank scrape, a different shape of integration, same reasoning
mpcashews_import.py's own docstring gives for its separation.

A question with no verifiable answer (premium/paywalled on NEETprep, so
correctOptionIndex came back null) is NEVER guessed -- it's persisted as
status="draft", correct_option=None, left OUT of the quiz's question
list, exactly like a real paper_ocr low-confidence question in
app/services/paper_persistence.py. An admin reviews/answers it manually
via the Question Bank before it can ever go live.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quiz import DifficultyLevel, Question, Quiz, QuizQuestion

logger = logging.getLogger(__name__)

EXTERNAL_SOURCE = "neetprep"

_WHITESPACE_RE = re.compile(r"\s+")


class NeetPrepImportError(RuntimeError):
    """Raised for a problem that stops the whole import before/without
    persisting anything -- an empty/malformed dataset. A single
    malformed question within an otherwise-good test is skipped and
    counted, never raised (see ImportSummary.errors)."""


@dataclass
class ImportSummary:
    test_id: str
    quiz_id: Optional[int] = None
    total_fetched: int = 0
    created: int = 0
    updated: int = 0
    linked: int = 0          # approved + linked into the quiz, gradable
    left_as_draft: int = 0   # no verifiable answer -- unlinked, needs review
    skipped: int = 0         # malformed (no text / <2 options)
    errors: List[str] = field(default_factory=list)


def clean_html(html: Optional[str]) -> str:
    """Strips HTML down to plain text -- the platform has no formula
    renderer (see app/services/paper_extraction.py's own "plain-text
    math" rule for previous-year papers, same constraint here), so any
    markup from NEETprep's rich-text question/option/explanation fields
    would otherwise render as literal angle-bracket soup.
    """
    if not html:
        return ""
    text = BeautifulSoup(html, "html.parser").get_text(separator=" ", strip=True)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _extract_options(options_raw) -> List[str]:
    """options_raw is the raw GraphQL `options` scalar -- defensively
    handles it coming back as a list of HTML strings (the common case)
    or a list of {"text": ...}-shaped dicts, since a JSON scalar field
    gives no compile-time guarantee of shape."""
    if not options_raw:
        return []
    cleaned = []
    for opt in options_raw:
        if isinstance(opt, dict):
            cleaned.append(clean_html(opt.get("text") or opt.get("html") or ""))
        else:
            cleaned.append(clean_html(str(opt)))
    return cleaned


def build_question_kwargs(q: dict, *, owner_id: Optional[int], organization_id: Optional[int]) -> dict:
    """Pure mapping from one raw extractor.py question dict to Question(
    **kwargs) -- no DB access, independently testable."""
    options = _extract_options(q.get("options_raw"))

    raw_index = q.get("correct_option_index")
    correct_option = (
        raw_index if isinstance(raw_index, int) and 0 <= raw_index < len(options) else None
    )

    tags = [t["tag"] for t in (q.get("tags") or []) if t.get("tag")]
    tags.append("source:neetprep")
    if q.get("premium"):
        tags.append("premium")
    if q.get("ncert"):
        tags.append("ncert")

    topics = q.get("topics") or []
    subtopics = q.get("subtopics") or []

    explanation = clean_html(q.get("explanation_html")) or clean_html(q.get("explanation_text"))

    return dict(
        owner_id=owner_id,
        organization_id=organization_id,
        text=clean_html(q.get("question_html")) or (q.get("question_title") or ""),
        options=options,
        correct_option=correct_option,
        explanation=explanation or None,
        question_type="multiple_choice",
        points=1,
        tags=tags,
        category=topics[0]["name"] if topics else None,
        topic=subtopics[0]["name"] if subtopics else None,
        year=str(q["year"]) if q.get("year") else None,
        is_active=True,
        # Never auto-publish an unverified answer -- matches
        # build_question_kwargs()'s "status is always draft" rule in
        # paper_persistence.py. A question WITH a verified
        # correct_option is safe to approve immediately since it's a
        # straight answer-key value, not a guess.
        status="approved" if correct_option is not None else "draft",
        answer_source="manual",
        external_source=EXTERNAL_SOURCE,
        external_id=str(q["question_id"]),
    )


async def _get_existing_question(db: AsyncSession, external_id: str) -> Optional[Question]:
    result = await db.execute(
        select(Question).where(
            Question.external_source == EXTERNAL_SOURCE,
            Question.external_id == external_id,
        )
    )
    return result.scalar_one_or_none()


def _section_names(sections) -> str:
    """test["sections"] from NEETprep is a list of
    [name, start_question_number, (optional) count] tuples, e.g.
    [["Physics - Section A", 1], ["Physics - Section B", 36, 10], ...]
    -- NOT a flat list of strings (a naive ", ".join(sections) crashes
    with TypeError the moment a section has a numeric second element).
    Extracts just the name (first element) from each, defensively
    handling a plain string entry too in case a future/other test's
    shape is simpler.
    """
    if not sections:
        return ""
    names = []
    for section in sections:
        if isinstance(section, (list, tuple)) and section:
            names.append(str(section[0]))
        else:
            names.append(str(section))
    return ", ".join(names)


async def _get_or_create_quiz(db: AsyncSession, test: dict, *, owner_id: Optional[int], organization_id: Optional[int]) -> Quiz:
    """Matched by title -- NEETprep test names are stable per test_id, so
    re-running an import for a test you've already pulled reuses the
    same Quiz instead of creating a duplicate."""
    title = f"{test['name']} ({test.get('exam') or 'NEETprep'})"

    result = await db.execute(select(Quiz).where(Quiz.title == title))
    quiz = result.scalar_one_or_none()
    if quiz:
        return quiz

    quiz = Quiz(
        owner_id=owner_id,
        organization_id=organization_id,
        title=title,
        description=f"Imported from NEETprep test {test.get('test_id')}.",
        difficulty=DifficultyLevel.medium,
        subject=test.get("exam") or "NEET",
        topic=_section_names(test.get("sections")) or "Full Length",
        quiz_type="scheduled",
        audience="all",
        is_active=True,
        instructions="Answer all questions carefully.",
        duration_minutes=test.get("duration_minutes"),
        status="draft",  # admin reviews/publishes after checking the import
        passing_percentage=40,
        max_attempts=3,
        allow_retakes=True,
        show_results=True,
        show_answers=True,
        show_explanations=True,
        allow_navigation=True,
        allow_bookmarking=True,
        allow_question_review=True,
        security_settings={},
        timezone="Asia/Kolkata",
        scoring_mode="fixed",
        year=test.get("year"),
    )
    db.add(quiz)
    await db.flush()
    return quiz


async def _link_question_to_quiz(db: AsyncSession, quiz: Quiz, question: Question, order_index: int) -> None:
    result = await db.execute(
        select(QuizQuestion).where(
            QuizQuestion.quiz_id == quiz.id,
            QuizQuestion.question_id == question.id,
        )
    )
    if result.scalar_one_or_none():
        return
    db.add(QuizQuestion(quiz_id=quiz.id, question_id=question.id, order_index=order_index))


async def import_test(
    db: AsyncSession,
    dataset: dict,
    *,
    owner_id: Optional[int],
    organization_id: Optional[int] = None,
) -> ImportSummary:
    """Upserts every question in `dataset` (the exact shape
    extractor.extract_test() produces/saves) into the Question bank, and
    links every question WITH a verified answer into a Quiz. Commits once
    at the end -- a single malformed question is skipped and recorded in
    ImportSummary.errors rather than aborting the whole test.
    """
    test = dataset.get("test")
    questions = dataset.get("questions") or []
    if not test or not questions:
        raise NeetPrepImportError("dataset has no 'test' metadata or no 'questions'")

    summary = ImportSummary(test_id=str(test.get("test_id")))

    quiz = await _get_or_create_quiz(db, test, owner_id=owner_id, organization_id=organization_id)
    summary.quiz_id = quiz.id
    summary.total_fetched = len(questions)

    order_index = 1
    for q in questions:
        if not q.get("question_html") and not q.get("question_title"):
            summary.skipped += 1
            summary.errors.append(f"neetprep id {q.get('question_id')}: missing question text, skipped")
            continue

        kwargs = build_question_kwargs(q, owner_id=owner_id, organization_id=organization_id)

        if len(kwargs["options"]) < 2:
            summary.skipped += 1
            summary.errors.append(f"neetprep id {q.get('question_id')}: fewer than 2 options, skipped")
            continue

        existing = await _get_existing_question(db, kwargs["external_id"])
        if existing is not None:
            for key, value in kwargs.items():
                setattr(existing, key, value)
            question = existing
            summary.updated += 1
        else:
            question = Question(**kwargs)
            db.add(question)
            await db.flush()
            summary.created += 1

        if question.status == "approved":
            await _link_question_to_quiz(db, quiz, question, order_index)
            order_index += 1
            summary.linked += 1
        else:
            summary.left_as_draft += 1

    await db.commit()

    logger.info(
        "neetprep import test=%s quiz=%s fetched=%d created=%d updated=%d "
        "linked=%d draft=%d skipped=%d",
        summary.test_id, summary.quiz_id, summary.total_fetched,
        summary.created, summary.updated, summary.linked,
        summary.left_as_draft, summary.skipped,
    )
    return summary
