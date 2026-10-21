"""Admin AI Question Chat -- conversational companion to the form-based
Admin AI Question Generator (app/routers/ai_admin.py).

    Admin AI Chat UI
        -> POST /admin/ai/chat/conversations/{id}/messages
        -> Gemini plan call (app/services/ai_chat.py: generate_chat_turn)
        -> zero or more actions against the conversation's AIQuestionBatch:
           generate new drafts / update a draft in place / delete a draft
        -> Admin Question Editor shows the updated question list
        -> Admin approves (same POST /admin/ai/batches/{id}/approve route
           the form-based generator uses, or the mirror below)

A conversation drives exactly one AIQuestionBatch, created lazily on its
first "generate" action -- see AIConversation.batch_id in
app/models/quiz.py. Every route here is scoped the same way as
app/routers/ai_admin.py (scope_owned -- an org Admin sees every manager's
conversations, a Manager only their own).
"""
import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.quiz import AIConversation, AIQuestionBatch, Question
from app.models.user import User
from app.core.security import get_admin_user
from app.schemas.ai_chat import (
    AIChatMessageIn,
    AIChatTurnResponse,
    AIConversationCreate,
    AIConversationDetailOut,
    AIConversationOut,
)
from app.schemas.ai_quiz import AIApproveBatchResponse, AIQuestionDraftOut
from app.services.ai_chat import generate_chat_turn
from app.services.rbac import scope_owned

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/ai/chat", tags=["AI Question Chat"])


async def _get_owned_conversation_or_404(db: AsyncSession, conversation_id: int, current_user: User) -> AIConversation:
    conv = (await db.execute(
        scope_owned(
            select(AIConversation).where(AIConversation.id == conversation_id),
            AIConversation,
            current_user,
        )
    )).scalar_one_or_none()
    if not conv:
        raise HTTPException(404, "Conversation not found")
    return conv


async def _batch_questions(db: AsyncSession, batch_id: int) -> List[Question]:
    return list((await db.execute(
        select(Question).where(Question.generation_batch_id == batch_id).order_by(Question.id)
    )).scalars().all())


def _conversation_detail(conv: AIConversation, messages, questions) -> AIConversationDetailOut:
    """Builds AIConversationDetailOut WITHOUT ever calling
    AIConversationDetailOut.model_validate(conv) directly -- that schema
    declares `messages`/`questions` fields, and from_attributes validation
    would try to read conv.messages/conv.questions as ORM relationship
    attributes, triggering a lazy-load outside of an awaited context
    (MissingGreenlet). AIConversationOut has no such fields, so validating
    against that first is safe, then the detail model is built from plain
    already-fetched data."""
    base = AIConversationOut.model_validate(conv)
    return AIConversationDetailOut(
        **base.model_dump(),
        messages=messages,
        questions=[AIQuestionDraftOut.model_validate(q) for q in questions],
    )


# ── Conversations ─────────────────────────────────────────────────────

@router.get("", response_model=List[AIConversationOut])
async def list_conversations(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_admin_user)):
    q = scope_owned(select(AIConversation), AIConversation, current_user).order_by(AIConversation.updated_at.desc())
    return (await db.execute(q)).scalars().all()


@router.post("", response_model=AIConversationDetailOut, status_code=201)
async def create_conversation(
    data: AIConversationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Opens a new, empty conversation. If `message` is provided, the
    first turn runs immediately (same as POST .../messages right after) so
    the UI can create-and-send in one request."""
    conv = AIConversation(owner_id=current_user.id, organization_id=current_user.organization_id)
    db.add(conv)
    await db.commit()
    await db.refresh(conv)

    if data.message and data.message.strip():
        try:
            await generate_chat_turn(
                db, conv, data.message.strip(), current_user,
                course_id=data.course_id, topic=data.topic, co_code=data.co_code,
                k_level=data.k_level, assessment_type=data.assessment_type, marks=data.marks,
            )
        except RuntimeError as exc:
            raise HTTPException(502, str(exc))
        await db.refresh(conv)

    from app.models.quiz import AIConversationMessage
    messages = list((await db.execute(
        select(AIConversationMessage).where(AIConversationMessage.conversation_id == conv.id).order_by(AIConversationMessage.id)
    )).scalars().all())
    questions = await _batch_questions(db, conv.batch_id) if conv.batch_id else []

    return _conversation_detail(conv, messages, questions)


@router.get("/{conversation_id}", response_model=AIConversationDetailOut)
async def get_conversation(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    conv = await _get_owned_conversation_or_404(db, conversation_id, current_user)

    from app.models.quiz import AIConversationMessage
    messages = list((await db.execute(
        select(AIConversationMessage).where(AIConversationMessage.conversation_id == conv.id).order_by(AIConversationMessage.id)
    )).scalars().all())
    questions = await _batch_questions(db, conv.batch_id) if conv.batch_id else []

    return _conversation_detail(conv, messages, questions)


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Deletes the chat thread only (cascades to its messages). The linked
    batch and its questions are left untouched -- discard those
    separately via DELETE /admin/ai/batches/{id} (app/routers/ai_admin.py)
    if they should go too, same as the form-based generator's batches."""
    conv = await _get_owned_conversation_or_404(db, conversation_id, current_user)
    await db.delete(conv)
    await db.commit()


@router.post("/{conversation_id}/messages", response_model=AIChatTurnResponse)
async def send_message(
    conversation_id: int,
    data: AIChatMessageIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    conv = await _get_owned_conversation_or_404(db, conversation_id, current_user)
    try:
        user_msg, assistant_msg, questions = await generate_chat_turn(
            db, conv, data.message, current_user,
            course_id=data.course_id, topic=data.topic, co_code=data.co_code,
            k_level=data.k_level, assessment_type=data.assessment_type, marks=data.marks,
        )
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))

    await db.refresh(conv)
    return AIChatTurnResponse(
        conversation=AIConversationOut.model_validate(conv),
        user_message=user_msg,
        assistant_message=assistant_msg,
        questions=[AIQuestionDraftOut.model_validate(q) for q in questions],
    )


@router.post("/{conversation_id}/approve", response_model=AIApproveBatchResponse)
async def approve_conversation_batch(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """The "Save All Questions" action -- approves every remaining draft
    in this conversation's batch in one go. Mirrors POST
    /admin/ai/batches/{id}/approve in app/routers/ai_admin.py."""
    conv = await _get_owned_conversation_or_404(db, conversation_id, current_user)
    if not conv.batch_id:
        raise HTTPException(400, "This conversation hasn't generated any questions yet")

    batch = (await db.execute(
        scope_owned(select(AIQuestionBatch).where(AIQuestionBatch.id == conv.batch_id), AIQuestionBatch, current_user)
    )).scalar_one_or_none()
    if not batch:
        raise HTTPException(404, "Batch not found")

    drafts = (await db.execute(
        scope_owned(
            select(Question).where(Question.generation_batch_id == batch.id, Question.status == "draft"),
            Question,
            current_user,
        )
    )).scalars().all()
    for q in drafts:
        q.status = "approved"
    await db.commit()
    for q in drafts:
        await db.refresh(q)

    return AIApproveBatchResponse(
        batch_id=batch.id,
        approved_count=len(drafts),
        questions=[AIQuestionDraftOut.model_validate(q) for q in drafts],
    )
