"""Admin endpoint(s) to pull questions from your mpcashews server into
this app's own Question bank -- see app/services/mpcashews_import.py for
the actual fetch+upsert logic; this router is just the HTTP surface.

Deliberately synchronous (awaited within the request) rather than a
background asyncio.create_task() job like app/services/auto_import.py
uses for PDF papers: one test's worth of questions is a fast,
network-bound GraphQL call (no OCR/parsing CPU work), so on a 2 vCPU box
it's cheap enough to just await and return the real result immediately.
If you later want to import many tests in one click, add a loop here (or
a background job) that calls import_test_questions() once per test_id --
the underlying function is already safe to call repeatedly and is
idempotent per test.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional

from app.core.security import get_admin_user
from app.database import get_db
from app.models.user import User
from app.services.mpcashews_import import (
    MpcashewsImportError,
    import_test_questions,
    preview_test_questions,
    search_tests,
)

router = APIRouter(prefix="/admin/question-bank/import/mpcashews", tags=["Admin", "Question Import"])


class MpcashewsImportRequest(BaseModel):
    test_id: str = Field(..., description="mpcashews numeric test id, e.g. '8784866'")
    category: Optional[str] = Field(
        None, description="Optional Question.category to tag every imported question with"
    )
    course_id: Optional[str] = Field(
        None, description="Override the default MPCASHEWS_COURSE_ID env var for this one call"
    )


class MpcashewsImportResponse(BaseModel):
    test_id: str
    total_fetched: int
    created: int
    updated: int
    skipped: int
    errors: List[str]
    # Bank ids of every row this run touched, split by whether it was a
    # fresh insert or an update to an already-imported row -- lets the
    # frontend jump straight into linking these into a quiz.
    created_ids: List[int] = []
    updated_ids: List[int] = []


class MpcashewsPreviewQuestion(BaseModel):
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


class MpcashewsPreviewResponse(BaseModel):
    test_id: str
    total_fetched: int
    to_create: int
    to_update: int
    invalid: int
    questions: List[MpcashewsPreviewQuestion]


class MpcashewsTestResult(BaseModel):
    test_id: str
    name: str


@router.post("", response_model=MpcashewsImportResponse)
async def import_mpcashews_test(
    body: MpcashewsImportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Fetch every question in one mpcashews test and upsert it into this
    admin's Question bank (owner_id/organization_id taken from the
    logged-in admin, same as every other question-creation route). The
    imported questions land in the bank with no quiz_id -- link them into
    an actual quiz afterwards via the existing Question Bank UI, same as
    AI-generated or CSV-imported questions."""
    try:
        summary = await import_test_questions(
            db,
            body.test_id,
            owner_id=current_user.id,
            organization_id=current_user.organization_id,
            category=body.category,
            course_id=body.course_id,
        )
    except MpcashewsImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return MpcashewsImportResponse(
        test_id=summary.test_id,
        total_fetched=summary.total_fetched,
        created=summary.created,
        updated=summary.updated,
        skipped=summary.skipped,
        errors=summary.errors,
        created_ids=summary.created_ids,
        updated_ids=summary.updated_ids,
    )


@router.get("/preview", response_model=MpcashewsPreviewResponse)
async def preview_mpcashews_test(
    test_id: str,
    course_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """No-write dry run of the import above: fetches the same mpcashews
    test and reports, per question, whether it's already in this admin's
    bank and whether it's well-formed enough to import -- so the Question
    Bank UI can show the admin what a real import would do (and let them
    back out) before POSTing to the write endpoint above."""
    try:
        summary = await preview_test_questions(
            db,
            test_id,
            course_id=course_id,
        )
    except MpcashewsImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return MpcashewsPreviewResponse(
        test_id=summary.test_id,
        total_fetched=summary.total_fetched,
        to_create=summary.to_create,
        to_update=summary.to_update,
        invalid=summary.invalid,
        questions=[
            MpcashewsPreviewQuestion(**vars(q)) for q in summary.questions
        ],
    )


@router.get("/tests", response_model=List[MpcashewsTestResult])
async def search_mpcashews_tests(
    q: str,
    course_id: Optional[str] = None,
    current_user: User = Depends(get_admin_user),
):
    """Search mpcashews test names, for the Question Bank UI's
    search-as-you-type box -- lets an admin pick a test instead of
    knowing/typing its raw numeric id up front.

    NOTE: search_tests()'s docstring (app/services/mpcashews_import.py /
    MpcashewsClient.search_tests) explains this is currently a
    best-effort guess at mpcashews' filter shape, not a confirmed one --
    replace that method's query once the real one is captured from
    mpcashews.in's own frontend. Nothing here or in the frontend needs to
    change when that happens.

    Returns [] for a query under 2 characters rather than erroring, so
    the frontend can safely call this on every keystroke without
    special-casing a near-empty box.
    """
    if not q or len(q.strip()) < 2:
        return []

    try:
        results = await search_tests(q, course_id=course_id)
    except MpcashewsImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return [MpcashewsTestResult(**r) for r in results]
