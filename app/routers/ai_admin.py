"""Admin AI Question Generator.

    Admin UI (subject/difficulty/count/types)
        -> POST /admin/ai/generate
        -> Gemini call + validation (app/services/ai_question_generator.py)
        -> saved as Question rows, status="draft", grouped under one
           AIQuestionBatch (app/models/quiz.py)
        -> admin reviews: edit / delete / add / approve
        -> approved questions behave exactly like any other bank question
           (see the status="approved" default filter on
           GET /admin/question-bank in app/routers/admin.py) and can be
           added to a quiz through the existing Question Bank endpoints.

Every route here is scoped the same way as the rest of the admin API
(scope_owned -- an org Admin sees every manager's batches/drafts, a
Manager only their own) and only ever touches Question rows this admin
can already see.
"""
import json
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.quiz import AIQuestionBatch, Question
from app.models.user import User
from app.core.security import get_admin_user
from app.schemas.ai_quiz import (
    AIApproveBatchResponse,
    AIBatchOut,
    AIDraftCreate,
    AIDraftUpdate,
    AIGenerateRequest,
    AIGenerateResponse,
    AIPublishBatchRequest,
    AIQuestionDraftOut,
)
from app.schemas.quiz import QuizOut
from app.services.ai_question_generator import generate_ai_questions, generate_ai_questions_stream
from app.services.academic_mapping import validate_academic_mapping
from app.services.question_bank import publish_batch_as_quiz
from app.services.question_types import validate_question_data
from app.services.rbac import scope_owned

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/ai", tags=["AI Question Generation"])


def _draft_out(q: Question) -> AIQuestionDraftOut:
    return AIQuestionDraftOut.model_validate(q)


async def _get_owned_batch_or_404(db: AsyncSession, batch_id: int, current_user: User) -> AIQuestionBatch:
    batch = (await db.execute(
        scope_owned(select(AIQuestionBatch).where(AIQuestionBatch.id == batch_id), AIQuestionBatch, current_user)
    )).scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Batch not found")
    return batch


async def _get_owned_draft_or_404(db: AsyncSession, question_id: int, current_user: User) -> Question:
    q = (await db.execute(
        scope_owned(
            select(Question).where(Question.id == question_id, Question.status == "draft"),
            Question,
            current_user,
        )
    )).scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Draft question not found")
    return q


# ── Generate ──────────────────────────────────────────────
@router.post("/generate", response_model=AIGenerateResponse, status_code=201)
async def generate_questions(
    data: AIGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Calls Gemini, saves every question that passes validation as a
    draft Question row under a new AIQuestionBatch, and returns the whole
    batch for immediate review. A batch row is created and committed
    up front (status="generating") so a mid-call failure still leaves an
    audit trail (status flips to "failed" with error_message set) instead
    of silently vanishing."""
    academic_context = await validate_academic_mapping(db, data, current_user)

    batch = AIQuestionBatch(
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        subject=data.subject,
        difficulty=data.difficulty.value,
        category=data.category or data.subject,
        question_types=data.question_types,
        requested_count=data.question_count,
        generated_count=0,
        tags=data.tags,
        # Academic-mapping metadata -- taken straight from the validated
        # request (never from Gemini's output), same DB-checked values
        # validate_academic_mapping() just confirmed above.
        course_id=data.course_id,
        topic=data.topic,
        co_code=data.co_code,
        k_level=data.k_level,
        assessment_type=data.assessment_type,
        status="generating",
    )
    db.add(batch)
    await db.commit()
    await db.refresh(batch)

    try:
        drafts, skipped = await generate_ai_questions(data, academic_context)
    except RuntimeError as exc:
        batch.status = "failed"
        batch.error_message = str(exc)
        await db.commit()
        raise HTTPException(502, str(exc))

    saved: List[Question] = []
    for draft in drafts:
        q = Question(
            quiz_id=None,
            owner_id=current_user.id,
            organization_id=current_user.organization_id,
            status="draft",
            generation_batch_id=batch.id,
            # Same validated-request values as the batch above -- NOT
            # anything Gemini returned (QuestionCreate/_RawQuestion never
            # carry these fields at all, so there's nothing from the model
            # to accidentally trust here).
            topic=data.topic,
            co_code=data.co_code,
            k_level=data.k_level,
            assessment_type=data.assessment_type,
            **draft.model_dump(),
        )
        db.add(q)
        saved.append(q)

    batch.generated_count = len(saved)
    if not saved:
        batch.status = "failed"
        batch.error_message = "; ".join(skipped) or "The model returned no usable questions"
    elif skipped:
        batch.status = "partial"
    else:
        batch.status = "completed"

    await db.commit()
    for q in saved:
        await db.refresh(q)

    return AIGenerateResponse(
        batch_id=batch.id,
        requested_count=data.question_count,
        generated_count=len(saved),
        questions=[_draft_out(q) for q in saved],
        skipped=skipped,
    )


# ── Generate (streamed, one question at a time) ──────────────
@router.post("/generate/stream")
async def generate_questions_stream(
    data: AIGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Same job as POST /generate, but streams NDJSON (one JSON object per
    line) so the admin UI can show each question the moment Gemini finishes
    it and it passes validation, instead of waiting for the whole batch.

    Line shapes:
      {"type": "question", "batch_id": ..., "question": <AIQuestionDraftOut>}
      {"type": "skipped",  "batch_id": ..., "reason": "..."}
      {"type": "error",    "batch_id": ..., "message": "..."}
      {"type": "done",     "batch_id": ..., "requested_count": ..., "generated_count": ..., "skipped": [...]}

    Same batch bookkeeping as the non-streaming route (status flips through
    generating -> completed/partial/failed as questions arrive), just
    committed incrementally instead of all at once at the end.
    """
    academic_context = await validate_academic_mapping(db, data, current_user)

    # Reuse an existing batch (one call per Unit/topic allocation row, all
    # landing in the same draft group) when the request carries a
    # batch_id -- re-checked here as an owned batch, never trusted as-is.
    # Falls back to creating a fresh batch, same as before, when omitted.
    reused_batch = data.batch_id is not None
    if reused_batch:
        batch = await _get_owned_batch_or_404(db, data.batch_id, current_user)
        batch.requested_count += data.question_count
        batch.status = "generating"
        await db.commit()
        await db.refresh(batch)
    else:
        batch = AIQuestionBatch(
            owner_id=current_user.id,
            organization_id=current_user.organization_id,
            subject=data.subject,
            difficulty=data.difficulty.value,
            category=data.category or data.subject,
            question_types=data.question_types,
            requested_count=data.question_count,
            generated_count=0,
            tags=data.tags,
            # Academic-mapping metadata -- taken straight from the validated
            # request (never from Gemini's output), same DB-checked values
            # validate_academic_mapping() just confirmed above.
            course_id=data.course_id,
            topic=data.topic,
            co_code=data.co_code,
            k_level=data.k_level,
            assessment_type=data.assessment_type,
            status="generating",
        )
        db.add(batch)
        await db.commit()
        await db.refresh(batch)

    # Baseline to add this call's results on top of, so a reused batch's
    # totals/status reflect every row generated into it so far, not just
    # this one call.
    baseline_generated_count = batch.generated_count

    async def event_stream():
        saved_count = 0
        skipped: List[str] = []
        try:
            async for kind, payload in generate_ai_questions_stream(data, academic_context):
                if kind == "question":
                    q = Question(
                        quiz_id=None,
                        owner_id=current_user.id,
                        organization_id=current_user.organization_id,
                        status="draft",
                        generation_batch_id=batch.id,
                        # Same validated-request values as the batch above
                        # -- NOT anything Gemini returned (QuestionCreate/
                        # _RawQuestion never carry these fields at all).
                        topic=data.topic,
                        co_code=data.co_code,
                        k_level=data.k_level,
                        assessment_type=data.assessment_type,
                        **payload.model_dump(),
                    )
                    db.add(q)
                    await db.commit()
                    await db.refresh(q)
                    saved_count += 1
                    out = _draft_out(q)
                    yield json.dumps({
                        "type": "question",
                        "batch_id": batch.id,
                        "question": out.model_dump(mode="json"),
                    }) + "\n"
                else:  # "skipped"
                    skipped.append(payload)
                    yield json.dumps({"type": "skipped", "batch_id": batch.id, "reason": payload}) + "\n"
        except RuntimeError as exc:
            batch.status = "failed"
            batch.error_message = str(exc)
            batch.generated_count = baseline_generated_count + saved_count
            await db.commit()
            yield json.dumps({"type": "error", "batch_id": batch.id, "message": str(exc)}) + "\n"
            return

        # Add onto whatever this batch already had (from earlier rows,
        # when reused) rather than overwriting -- a reused batch's counts
        # and status need to reflect every row generated into it so far.
        batch.generated_count = baseline_generated_count + saved_count
        if not batch.generated_count:
            batch.status = "failed"
            batch.error_message = "; ".join(skipped) or "The model returned no usable questions"
        elif skipped or (reused_batch and batch.status == "partial"):
            batch.status = "partial"
        else:
            batch.status = "completed"
        await db.commit()

        yield json.dumps({
            "type": "done",
            "batch_id": batch.id,
            "requested_count": data.question_count,
            "generated_count": saved_count,
            "skipped": skipped,
        }) + "\n"

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


# ── Batches ───────────────────────────────────────────────
@router.get("/batches", response_model=List[AIBatchOut])
async def list_batches(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    q = scope_owned(select(AIQuestionBatch), AIQuestionBatch, current_user).order_by(AIQuestionBatch.created_at.desc())
    batches = (await db.execute(q)).scalars().all()

    out: List[AIBatchOut] = []
    for b in batches:
        draft_count = (await db.execute(
            select(func.count(Question.id)).where(Question.generation_batch_id == b.id, Question.status == "draft")
        )).scalar() or 0
        approved_count = (await db.execute(
            select(func.count(Question.id)).where(Question.generation_batch_id == b.id, Question.status == "approved")
        )).scalar() or 0
        item = AIBatchOut.model_validate(b)
        item.draft_count = draft_count
        item.approved_count = approved_count
        out.append(item)
    return out


@router.get("/batches/{batch_id}/questions", response_model=List[AIQuestionDraftOut])
async def list_batch_questions(
    batch_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Every question from this batch regardless of status -- lets the
    review screen show drafts and already-approved items together."""
    await _get_owned_batch_or_404(db, batch_id, current_user)
    q = (
        scope_owned(select(Question).where(Question.generation_batch_id == batch_id), Question, current_user)
        .order_by(Question.id)
    )
    return (await db.execute(q)).scalars().all()


@router.delete("/batches/{batch_id}", status_code=204)
async def discard_batch(
    batch_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Discards every still-draft question from this batch. Any question
    from this batch already approved is left alone (it's a real bank
    question now) -- its generation_batch_id just gets cleared when the
    batch row is removed (ON DELETE SET NULL)."""
    batch = await _get_owned_batch_or_404(db, batch_id, current_user)
    drafts = (await db.execute(
        select(Question).where(Question.generation_batch_id == batch_id, Question.status == "draft")
    )).scalars().all()
    for q in drafts:
        await db.delete(q)
    await db.flush()
    await db.delete(batch)
    await db.commit()


@router.post("/batches/{batch_id}/publish", response_model=QuizOut)
async def publish_batch(
    batch_id: int,
    payload: AIPublishBatchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Turn this batch's already-approved questions straight into a real,
    editable/schedulable Quiz -- the AI Generator page's equivalent of
    POST /admin/question-sets/{id}/publish. Still-draft questions are left
    untouched (see publish_batch_as_quiz() in
    app/services/question_bank.py); approve them first if they should be
    included. The quiz starts in 'draft' status like any other quiz --
    use the normal PUT /admin/quizzes/{id} flow afterwards to configure
    duration, passing percentage, audience, etc."""
    batch = await _get_owned_batch_or_404(db, batch_id, current_user)
    try:
        quiz = await publish_batch_as_quiz(
            db,
            owner_id=current_user.id,
            organization_id=current_user.organization_id,
            batch=batch,
            title=payload.title,
            scheduled_start=payload.scheduled_start,
            scheduled_end=payload.scheduled_end,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    return quiz


@router.post("/batches/{batch_id}/approve", response_model=AIApproveBatchResponse)
async def approve_batch(
    batch_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Approves every remaining draft in this batch in one action."""
    await _get_owned_batch_or_404(db, batch_id, current_user)
    drafts = (await db.execute(
        scope_owned(
            select(Question).where(Question.generation_batch_id == batch_id, Question.status == "draft"),
            Question,
            current_user,
        )
    )).scalars().all()
    for q in drafts:
        q.status = "approved"
    await db.commit()
    for q in drafts:
        await db.refresh(q)
    return AIApproveBatchResponse(batch_id=batch_id, approved_count=len(drafts), questions=[_draft_out(q) for q in drafts])


# ── Individual drafts ─────────────────────────────────────
@router.get("/drafts", response_model=List[AIQuestionDraftOut])
async def list_drafts(
    batch_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    q = scope_owned(select(Question), Question, current_user).where(Question.status == "draft")
    if batch_id is not None:
        q = q.where(Question.generation_batch_id == batch_id)
    q = q.order_by(Question.id.desc())
    return (await db.execute(q)).scalars().all()


@router.post("/drafts", response_model=AIQuestionDraftOut, status_code=201)
async def add_draft(
    data: AIDraftCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """The "+ Add" action in the review UI -- manually adds one more
    draft question, optionally into an existing batch."""
    if not data.text.strip():
        raise HTTPException(400, "Question text is required")
    if data.generation_batch_id is not None:
        await _get_owned_batch_or_404(db, data.generation_batch_id, current_user)
    validate_question_data(data)
    fields = data.model_dump(exclude={"generation_batch_id"})
    q = Question(
        quiz_id=None,
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        status="draft",
        generation_batch_id=data.generation_batch_id,
        **fields,
    )
    db.add(q)
    await db.commit()
    await db.refresh(q)
    return q


@router.put("/drafts/{question_id}", response_model=AIQuestionDraftOut)
async def update_draft(
    question_id: int,
    data: AIDraftUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """The "✏️ Edit" action -- only reachable while the question is still
    a draft, same as delete/approve below."""
    q = await _get_owned_draft_or_404(db, question_id, current_user)
    if not data.text.strip():
        raise HTTPException(400, "Question text is required")
    validate_question_data(data)
    for field, value in data.model_dump().items():
        setattr(q, field, value)
    await db.commit()
    await db.refresh(q)
    return q


@router.delete("/drafts/{question_id}", status_code=204)
async def delete_draft(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    q = await _get_owned_draft_or_404(db, question_id, current_user)
    await db.delete(q)
    await db.commit()


@router.post("/drafts/{question_id}/approve", response_model=AIQuestionDraftOut)
async def approve_draft(
    question_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """The "✓ Approve" action for a single question."""
    q = await _get_owned_draft_or_404(db, question_id, current_user)
    q.status = "approved"
    await db.commit()
    await db.refresh(q)
    return q
