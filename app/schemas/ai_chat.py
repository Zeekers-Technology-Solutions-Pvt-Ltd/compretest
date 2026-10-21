"""Schemas for the Admin AI Question Chat (app/routers/ai_chat.py) -- a
conversational, alongside-not-replacing companion to the form-based Admin
AI Question Generator (see app/schemas/ai_quiz.py + app/routers/ai_admin.py).

Flow: the admin talks in plain English inside one AIConversation ("generate
10 medium Python questions...", "make question 3 harder", "delete question
7"). Each message is turned into structured actions against that
conversation's AIQuestionBatch by generate_chat_turn() in
app/services/ai_chat.py -- new questions saved as drafts, existing drafts
edited/deleted in place. See app/models/quiz.py's AIConversation /
AIConversationMessage for the persisted shape.
"""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.ai_quiz import ALLOWED_K_LEVELS, AIQuestionDraftOut


def _check_k_level(v: Optional[str]) -> Optional[str]:
    if v is None:
        return v
    v = v.strip().upper()
    if v not in ALLOWED_K_LEVELS:
        raise ValueError(f"Unknown k_level '{v}' -- expected one of {', '.join(sorted(ALLOWED_K_LEVELS))}")
    return v


def _check_assessment_type(v: Optional[str]) -> Optional[str]:
    # Only normalizes shape here, same as AIGenerateRequest's
    # _normalize_assessment_type in app/schemas/ai_quiz.py -- assessment
    # types are admin-CRUD-able and org-scoped now, so there's no fixed
    # set left to check against at this layer. The real check happens in
    # validate_academic_mapping() (app/services/academic_mapping.py),
    # called from generate_chat_turn() once organization_id is available.
    if v is None:
        return v
    v = v.strip().upper()
    return v or None


class AIChatMessageIn(BaseModel):
    message: str = Field(min_length=1)

    # ── Academic mapping (OBE) additions ──
    # Optional per-turn context, same fields/semantics as
    # AIGenerateRequest in app/schemas/ai_quiz.py -- lets the chat UI's
    # Course/Topic/CO/K-Level/Assessment-type/Marks selectors apply to
    # whatever this message generates. Re-validated against the DB in
    # generate_chat_turn() (app/services/ai_chat.py) exactly like the
    # form-based generator; a message that leaves these unset falls back
    # to the conversation's existing batch (if any), same as
    # subject/difficulty/category/tags already do.
    course_id: Optional[int] = None
    topic: Optional[str] = None
    co_code: Optional[str] = None
    k_level: Optional[str] = None
    assessment_type: Optional[str] = None
    marks: Optional[float] = Field(default=None, gt=0)

    @field_validator("k_level")
    @classmethod
    def _validate_k_level(cls, v: Optional[str]) -> Optional[str]:
        return _check_k_level(v)

    @field_validator("assessment_type")
    @classmethod
    def _validate_assessment_type(cls, v: Optional[str]) -> Optional[str]:
        return _check_assessment_type(v)


class AIConversationCreate(BaseModel):
    """Optional first message -- POSTing an empty body just opens a new,
    empty conversation the admin can type into."""
    message: Optional[str] = None

    # Same optional academic-mapping fields as AIChatMessageIn above,
    # applied to the first turn when `message` is also provided.
    course_id: Optional[int] = None
    topic: Optional[str] = None
    co_code: Optional[str] = None
    k_level: Optional[str] = None
    assessment_type: Optional[str] = None
    marks: Optional[float] = Field(default=None, gt=0)

    @field_validator("k_level")
    @classmethod
    def _validate_k_level(cls, v: Optional[str]) -> Optional[str]:
        return _check_k_level(v)

    @field_validator("assessment_type")
    @classmethod
    def _validate_assessment_type(cls, v: Optional[str]) -> Optional[str]:
        return _check_assessment_type(v)


class AIChatMessageOut(BaseModel):
    id: int
    role: str
    content: str
    # Short human-readable notes on what this turn did to the batch, e.g.
    # ["Generated 6 questions", "Updated question 3"] -- purely for
    # transcript display, see AIConversationMessage.actions_summary.
    actions_summary: List[str] = Field(default_factory=list)
    created_at: datetime

    class Config:
        from_attributes = True


class AIConversationOut(BaseModel):
    id: int
    title: Optional[str] = None
    batch_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class AIConversationDetailOut(AIConversationOut):
    messages: List[AIChatMessageOut] = Field(default_factory=list)
    # Every question (draft or approved) currently in this conversation's
    # batch, in display order -- same "question N" numbering the admin
    # sees is what chat instructions like "make question 3 harder" refer
    # to. Empty until the first "generate" action lands.
    questions: List[AIQuestionDraftOut] = Field(default_factory=list)


class AIChatTurnResponse(BaseModel):
    """Returned after POST .../messages -- the conversation's fresh state
    plus the batch's full current question list, so the chat UI can
    re-render question cards without a second round trip. Includes the
    admin's own persisted message (not just the assistant's reply) so the
    caller can render the real transcript entry instead of hanging onto
    its own optimistic copy."""
    conversation: AIConversationOut
    user_message: AIChatMessageOut
    assistant_message: AIChatMessageOut
    questions: List[AIQuestionDraftOut] = Field(default_factory=list)
