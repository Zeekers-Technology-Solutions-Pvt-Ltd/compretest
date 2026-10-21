"""Imports questions from your mpcashews server into this app's own
Question bank (app/models/quiz.py Question) -- self-contained glue
between app/services/mpcashews_client.py (fetch + clean) and this app's
own create/update conventions, same "adapter fetches, this module maps +
persists" split as app/services/auto_import.py uses for previous-year
papers.

Idempotent: every question is matched on (external_source="mpcashews",
external_id=<mpcashews' own numeric id>) -- see the unique constraint
added in alembic/versions/f7a2c9b4e1d6 -- so re-running an import for a
test you've already pulled updates the existing rows (in case the
source question was edited) instead of creating duplicates every time.

Not wired into the exam_sources/ Official Exam Source Resolver package:
that package is specifically for verifying official-source PDF URLs
exist (see its own base.py docstring, "DO NOT BUILD A UNIVERSAL
SCRAPER") -- a live GraphQL question bank you already run yourself is a
different shape of integration entirely, so it gets its own small
module instead of being force-fit into that contract.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quiz import Question
from app.services.mpcashews_client import MpcashewsClient, MpcashewsClientError, MpcashewsQuestion

logger = logging.getLogger(__name__)

EXTERNAL_SOURCE = "mpcashews"


class MpcashewsImportError(RuntimeError):
    """Raised for a problem that stops the whole import before/without
    persisting anything -- e.g. an invalid test_id or the source being
    unreachable. A single malformed question within an otherwise-good
    batch is skipped and counted, never raised (see ImportSummary.errors
    below)."""


@dataclass
class ImportSummary:
    test_id: str
    total_fetched: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: List[str] = None
    # Primary keys of every Question row this run touched, split by
    # whether it was a fresh INSERT or an update to an already-imported
    # row -- lets the frontend link the results straight into a quiz
    # (POST .../questions/{id}/link) without a second lookup.
    created_ids: List[int] = None
    updated_ids: List[int] = None

    def __post_init__(self):
        if self.errors is None:
            self.errors = []
        if self.created_ids is None:
            self.created_ids = []
        if self.updated_ids is None:
            self.updated_ids = []


@dataclass
class PreviewQuestion:
    """One mpcashews question as it would be imported, annotated with
    what import_test_questions would actually do with it -- shown to the
    admin before they commit to a real (write) import."""

    external_id: str
    question_num: Optional[int]
    question_text: str
    image_urls: List[str]
    options: List[str]
    correct_option_index: Optional[int]
    explanation: str
    year: Optional[int]
    exam: Optional[str]
    tags: List[str]
    already_imported: bool
    existing_question_id: Optional[int]
    valid: bool
    issue: Optional[str] = None


@dataclass
class PreviewSummary:
    test_id: str
    total_fetched: int = 0
    to_create: int = 0
    to_update: int = 0
    invalid: int = 0
    questions: List[PreviewQuestion] = None

    def __post_init__(self):
        if self.questions is None:
            self.questions = []


def build_question_kwargs(
    q: MpcashewsQuestion,
    *,
    owner_id: int,
    organization_id: Optional[int],
    category: Optional[str],
) -> dict:
    """Maps one cleaned mpcashews question onto this app's Question
    columns. Kept as a pure function (no db access) so it's independently
    testable/reviewable against the model's actual field meanings."""
    return dict(
        owner_id=owner_id,
        organization_id=organization_id,
        text=q.question_text,
        options=q.options,
        correct_option=q.correct_option_index,
        explanation=q.explanation or None,
        question_type="multiple_choice",
        # These are your own, previously admin-authored questions on
        # mpcashews -- not an OCR pass or an LLM guess -- so "manual" is
        # the accurate answer_source value (see its own docstring on
        # Question in app/models/quiz.py), not "llm_guess"/"official_key"
        # which mean something more specific.
        answer_source="manual",
        category=category,
        tags=q.tags or (q.topics + q.subtopics),
        year=str(q.year) if q.year else None,
        image_url=q.image_urls[0] if q.image_urls else None,
        is_active=True,
        status="approved",
        external_source=EXTERNAL_SOURCE,
        external_id=q.external_id,
    )


async def _get_existing(db: AsyncSession, external_id: str) -> Optional[Question]:
    result = await db.execute(
        select(Question).where(
            Question.external_source == EXTERNAL_SOURCE,
            Question.external_id == external_id,
        )
    )
    return result.scalar_one_or_none()


async def search_tests(
    query: str,
    *,
    course_id: Optional[str] = None,
    limit: int = 20,
) -> List[dict]:
    """Thin wrapper around MpcashewsClient.search_tests -- kept here
    (rather than called directly from the router) purely so it goes
    through the same MpcashewsClientError -> MpcashewsImportError
    translation as preview_test_questions/import_test_questions. See the
    client method's own docstring for the important caveat: this is a
    best-effort guess at mpcashews' filter shape, not a confirmed one.
    """
    async with MpcashewsClient(course_id=course_id) as client:
        try:
            return await client.search_tests(query, limit=limit)
        except MpcashewsClientError as exc:
            raise MpcashewsImportError(str(exc)) from exc


async def preview_test_questions(
    db: AsyncSession,
    test_id: str,
    *,
    course_id: Optional[str] = None,
) -> PreviewSummary:
    """Read-only counterpart to import_test_questions: fetches the same
    mpcashews test but never writes to the db. Every question is
    annotated with whether it already exists in this app's bank (matched
    the same way import_test_questions matches it, on
    (external_source="mpcashews", external_id)) and whether it's
    well-formed enough to import at all, so the admin can see exactly
    what a real import would do before running one."""
    if not test_id or not test_id.strip().isdigit():
        raise MpcashewsImportError(f"test_id must be numeric, got {test_id!r}")

    summary = PreviewSummary(test_id=test_id)

    async with MpcashewsClient(course_id=course_id) as client:
        try:
            questions = await client.fetch_test_questions(test_id)
        except MpcashewsClientError as exc:
            raise MpcashewsImportError(str(exc)) from exc

    summary.total_fetched = len(questions)

    for q in questions:
        issue: Optional[str] = None
        if not q.question_text or len(q.options) < 2 or q.correct_option_index is None:
            issue = "missing text/options/answer"
        elif not (0 <= q.correct_option_index < len(q.options)):
            issue = "correct_option_index out of range"

        existing = None if issue else await _get_existing(db, q.external_id)

        summary.questions.append(
            PreviewQuestion(
                external_id=q.external_id,
                question_num=q.question_num,
                question_text=q.question_text,
                image_urls=q.image_urls,
                options=q.options,
                correct_option_index=q.correct_option_index,
                explanation=q.explanation,
                year=q.year,
                exam=q.exam,
                tags=q.tags,
                already_imported=existing is not None,
                existing_question_id=existing.id if existing else None,
                valid=issue is None,
                issue=issue,
            )
        )

        if issue:
            summary.invalid += 1
        elif existing is not None:
            summary.to_update += 1
        else:
            summary.to_create += 1

    return summary


async def import_test_questions(
    db: AsyncSession,
    test_id: str,
    *,
    owner_id: int,
    organization_id: Optional[int],
    category: Optional[str] = None,
    course_id: Optional[str] = None,
) -> ImportSummary:
    """Fetches every question in one mpcashews test and upserts it into
    this app's Question bank (no quiz_id set -- these land in the bank,
    same as any other bank question; an admin links them into an actual
    quiz afterwards via the existing Question Bank UI /
    link_question_to_quiz(), same as AI-generated or CSV-imported
    questions already work).

    Commits once at the end (all-or-nothing for the successfully-parsed
    questions in this test) -- a single malformed node from mpcashews
    (missing text, no options) is skipped and recorded in
    ImportSummary.errors rather than aborting the whole test's import.
    """
    if not test_id or not test_id.strip().isdigit():
        raise MpcashewsImportError(f"test_id must be numeric, got {test_id!r}")

    summary = ImportSummary(test_id=test_id)

    async with MpcashewsClient(course_id=course_id) as client:
        try:
            questions = await client.fetch_test_questions(test_id)
        except MpcashewsClientError as exc:
            raise MpcashewsImportError(str(exc)) from exc

    summary.total_fetched = len(questions)
    # Freshly-added rows only get a real primary key once the INSERT has
    # actually run (after commit) -- collect them here so we can refresh
    # and report their ids without a second query per row.
    new_objects: List[Question] = []

    for q in questions:
        if not q.question_text or len(q.options) < 2 or q.correct_option_index is None:
            summary.skipped += 1
            summary.errors.append(
                f"mpcashews id {q.external_id}: missing text/options/answer, skipped"
            )
            continue
        if not (0 <= q.correct_option_index < len(q.options)):
            summary.skipped += 1
            summary.errors.append(
                f"mpcashews id {q.external_id}: correct_option_index out of range, skipped"
            )
            continue

        kwargs = build_question_kwargs(
            q, owner_id=owner_id, organization_id=organization_id, category=category
        )

        existing = await _get_existing(db, q.external_id)
        if existing is not None:
            for key, value in kwargs.items():
                setattr(existing, key, value)
            summary.updated += 1
            summary.updated_ids.append(existing.id)
        else:
            new_question = Question(**kwargs)
            db.add(new_question)
            new_objects.append(new_question)
            summary.created += 1

    await db.commit()
    for obj in new_objects:
        await db.refresh(obj)
    summary.created_ids = [obj.id for obj in new_objects]
    logger.info(
        "mpcashews import test=%s fetched=%d created=%d updated=%d skipped=%d",
        test_id, summary.total_fetched, summary.created, summary.updated, summary.skipped,
    )
    return summary
