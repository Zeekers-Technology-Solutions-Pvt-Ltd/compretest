"""Gemini-backed orchestration for the Admin AI Question Chat
(app/routers/ai_chat.py).

Each admin message is turned into a small structured "plan" (one Gemini
call, response_schema=_ChatTurnPlan) listing zero or more actions --
generate a batch of new questions, update one existing draft in place, or
delete one -- plus a short natural-language reply to show in the
transcript. Deliberately NOT full multi-step function-calling: a single
structured-JSON decision per turn gives the same reliability for this use
case (bounded action types, one turn = one admin message) with far less
moving parts, and keeps every action auditable/interruptible rather than
letting the model chain tool calls on its own.

"update"/"delete" target an existing draft by its 1-based position in the
batch's current draft list (the same numbering the admin sees in the
review UI) -- resolved against a snapshot taken at the start of the turn,
so "make question 3 harder" always means the 3rd draft as the admin was
looking at it when they typed the message, even if an earlier action in
the same turn deletes/adds questions.

Generation itself (both the whole-batch and single-question-update paths)
reuses app/services/ai_question_generator.py -- this module only adds the
"which action(s) does this message want" planning step and the DB
bookkeeping (AIConversation/AIConversationMessage/AIQuestionBatch/Question
rows) around it.
"""
import json
import logging
import os
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quiz import AIConversation, AIConversationMessage, AIQuestionBatch, DifficultyLevel, Question
from app.models.user import User
from app.schemas.ai_quiz import AIGenerateRequest
from app.services.academic_mapping import validate_academic_mapping
from app.services.ai_question_generator import (
    ALLOWED_TYPES,
    generate_ai_questions,
    regenerate_ai_question,
)

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


# ── The structured plan Gemini returns for one chat turn ────────────────

class _ChatAction(BaseModel):
    action: Literal["generate", "update", "delete", "none"] = "none"

    # "update" / "delete" -- 1-based position in the numbered draft list
    # shown to Gemini in the prompt (matches what the admin sees on screen).
    target_question_number: Optional[int] = None

    # "update" -- plain-English description of the change to make (e.g.
    # "make it harder", "change option B to something about closures").
    instruction: Optional[str] = None

    # "generate" -- same shape as the form-based generator's request.
    # Any field left blank falls back to the conversation's existing
    # batch defaults (see _resolve_generate_request below).
    subject: Optional[str] = None
    difficulty: Optional[str] = None
    question_count: Optional[int] = None
    question_types: List[str] = Field(default_factory=list)
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list)


class _ChatTurnPlan(BaseModel):
    reply: str = ""
    actions: List[_ChatAction] = Field(default_factory=list)


# ── Prompt building ──────────────────────────────────────────────────────

def _question_summary_for_prompt(q: Question, number: int) -> Dict[str, Any]:
    """Compact, numbered view of one draft question -- just enough for
    Gemini to understand what "question N" refers to and decide what an
    update instruction should change, without shipping every column."""
    return {
        "number": number,
        "id": q.id,
        "question_type": q.question_type,
        "text": q.text,
        "options": q.options,
        "correct_option": q.correct_option,
        "correct_options": q.correct_options,
        "expected_answers": q.expected_answers,
        "matching_data": q.matching_data,
        "difficulty": q.difficulty,
    }


def _build_plan_prompt(
    history: List[AIConversationMessage],
    draft_questions: List[Question],
    user_message: str,
    batch: Optional[AIQuestionBatch],
) -> str:
    numbered = [_question_summary_for_prompt(q, i + 1) for i, q in enumerate(draft_questions)]
    history_lines = []
    for m in history[-10:]:
        history_lines.append(f"{m.role}: {m.content}")

    batch_context = ""
    if batch:
        batch_context = (
            f"Current batch defaults -- subject: {batch.subject!r}, "
            f"difficulty: {batch.difficulty!r}, category: {batch.category!r}, "
            f"tags: {batch.tags!r}. Use these for any \"generate\" action field "
            f"the admin doesn't explicitly override."
        )

    return f"""
You are the planning layer behind an Admin AI Question Chat -- a chat UI
where an exam admin asks in plain English for quiz questions to be
generated, edited, or removed. You do not write question content yourself;
you decide WHICH actions this message calls for and hand off the details.

{batch_context}

Questions currently in the batch (1-based numbering, matches what the
admin sees on screen):
{json.dumps(numbered, indent=2) if numbered else "(none yet)"}

Recent conversation:
{chr(10).join(history_lines) if history_lines else "(this is the first message)"}

Admin's new message: {user_message!r}

Decide zero or more actions:
- "generate": the admin wants NEW questions added to the batch. Fill
  subject/difficulty/question_count/question_types/category/tags from
  their message; leave a field blank/empty to fall back to the batch
  defaults above (or sensible values if there is no batch yet).
  question_types must only use: {sorted(ALLOWED_TYPES)}.
- "update": the admin wants an EXISTING numbered question changed
  (harder/easier, reworded, a different option, a different correct
  answer, etc). Set target_question_number to the number from the list
  above, and instruction to a clear, self-contained description of the
  change (Gemini will use only your instruction text, not the raw
  message, to make the edit).
- "delete": the admin wants an existing numbered question removed. Set
  target_question_number.
- "none": the message is just a question/comment/greeting with no action
  to take (e.g. "why did you pick that answer?", "thanks").

A single message can produce multiple actions (e.g. "delete question 2
and make question 5 easier" is a delete action + an update action).
Multiple updates/deletes may reference different numbers from the list
above in one message.

Always include a short, friendly "reply" (1-2 sentences, like a helpful
assistant chat message, e.g. "Sure! I've generated 10 questions." or
"Done -- question 3 is now harder."). If action is "none", reply should
just answer/acknowledge the message conversationally.

Return only the JSON object described by the response schema -- no
markdown fences, no commentary.
"""


def _call_gemini_plan_sync(prompt: str) -> _ChatTurnPlan:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "AI question chat requires the 'google-genai' package -- run "
            "`pip install google-genai` (or add it to requirements.txt and "
            "reinstall) and restart the server"
        ) from exc

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set on the server")

    client = genai.Client(api_key=api_key, http_options={"timeout": 120000})

    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_ChatTurnPlan,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:
        logger.exception("Gemini chat-plan call failed")
        raise RuntimeError(f"AI chat request failed: {exc}") from exc

    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        return parsed

    raw_text = (getattr(response, "text", None) or "").strip()
    if not raw_text:
        raise RuntimeError("Gemini returned an empty response")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Gemini did not return valid JSON: {exc}") from exc
    return _ChatTurnPlan.model_validate(data)


# ── Converting a Question row back into the "raw" shape used for updates ──

def _question_to_raw_dict(q: Question) -> Dict[str, Any]:
    match_pairs: List[Dict[str, str]] = []
    if q.question_type == "matching":
        md = q.matching_data or {}
        left = md.get("left") or []
        right = md.get("right") or []
        mapping = md.get("correct_mapping") or {}
        for i, term in enumerate(left):
            right_idx = mapping.get(str(i))
            definition = right[right_idx] if isinstance(right_idx, int) and 0 <= right_idx < len(right) else ""
            match_pairs.append({"left": term, "right": definition})

    correct_boolean = None
    if q.question_type == "true_false" and q.correct_option is not None:
        correct_boolean = q.correct_option == 0

    return {
        "question_type": q.question_type,
        "question_text": q.text,
        "options": q.options or [],
        "correct_option_index": q.correct_option,
        "correct_option_indices": q.correct_options or [],
        "correct_boolean": correct_boolean,
        "expected_answers": q.expected_answers or [],
        "match_pairs": match_pairs,
        "explanation": q.explanation,
        "model_answer": q.explanation if q.question_type == "essay" else None,
        "category": q.category,
    }


def _resolve_generate_request(
    action: _ChatAction,
    batch: Optional[AIQuestionBatch],
    turn_context: Optional[Dict[str, Any]] = None,
) -> AIGenerateRequest:
    """Same subject/difficulty/etc fallback pattern as before, plus the
    optional academic-mapping fields from `turn_context` (the chat
    message's own course_id/topic/co_code/k_level/assessment_type/marks --
    see AIChatMessageIn in app/schemas/ai_chat.py).

    course_id/topic/co_code/k_level/assessment_type fall back to the
    conversation's existing batch when the turn doesn't set them, same as
    subject/category/tags above -- so once a batch has academic context
    (whether set on its very first generate turn, or inherited from a
    batch created by the form-based generator), later chat turns keep
    using it without the admin having to re-select every time.

    marks has no such fallback -- AIQuestionBatch has no `marks` column
    (see app/models/quiz.py), so it's a pure per-turn value: unset unless
    this specific turn provided one.
    """
    turn_context = turn_context or {}
    subject = action.subject or (batch.subject if batch else None) or "General"
    difficulty = action.difficulty or (batch.difficulty if batch else None) or "medium"
    if difficulty not in {"easy", "medium", "hard"}:
        difficulty = "medium"
    question_types = [t for t in action.question_types if t in ALLOWED_TYPES] or (
        list(batch.question_types) if batch and batch.question_types else ["multiple_choice"]
    )
    count = action.question_count or 5
    count = max(1, min(50, count))
    category = action.category or (batch.category if batch else None)
    tags = action.tags or (list(batch.tags) if batch and batch.tags else [])

    course_id = turn_context.get("course_id")
    if course_id is None:
        course_id = batch.course_id if batch else None
    topic = turn_context.get("topic") or (batch.topic if batch else None)
    co_code = turn_context.get("co_code") or (batch.co_code if batch else None)
    k_level = turn_context.get("k_level") or (batch.k_level if batch else None)
    assessment_type = turn_context.get("assessment_type") or (batch.assessment_type if batch else None)
    marks = turn_context.get("marks")

    return AIGenerateRequest(
        subject=subject,
        difficulty=DifficultyLevel(difficulty),
        question_count=count,
        question_types=question_types,
        category=category,
        tags=tags,
        course_id=course_id,
        topic=topic,
        co_code=co_code,
        k_level=k_level,
        assessment_type=assessment_type,
        marks=marks,
    )


async def generate_chat_turn(
    db: AsyncSession,
    conversation: AIConversation,
    user_message: str,
    current_user: User,
    *,
    course_id: Optional[int] = None,
    topic: Optional[str] = None,
    co_code: Optional[str] = None,
    k_level: Optional[str] = None,
    assessment_type: Optional[str] = None,
    marks: Optional[float] = None,
) -> Tuple[AIConversationMessage, AIConversationMessage, List[Question]]:
    """Runs one full turn: persist the admin's message, plan+execute
    actions against the conversation's batch, persist the assistant's
    reply, and return both messages plus the current batch question list.

    course_id/topic/co_code/k_level/assessment_type/marks are this turn's
    optional academic-mapping context (see AIChatMessageIn in
    app/schemas/ai_chat.py) -- applied to any "generate" action this turn
    produces via _resolve_generate_request, which falls back to the
    conversation's existing batch when a field is left unset here (except
    marks, which has no batch-level home -- see that function's
    docstring).

    Raises RuntimeError only for total planning failure (missing
    package/key, network error, unparsable plan) -- the caller (see
    POST .../messages in app/routers/ai_chat.py) turns that into a 502.
    Failures inside a single action (e.g. one regenerate call failing, or
    an invalid course_id/co_code/topic for a "generate" action) are caught
    per-action and recorded as a skipped/error note in actions_summary
    rather than aborting the whole turn.

    Returns (user_message_row, assistant_message_row, current batch
    question list) -- both persisted messages are handed back (not just
    the assistant's reply) so callers can render the real transcript
    entry for what the admin sent instead of keeping their own
    optimistic copy around.
    """
    turn_context: Dict[str, Any] = {
        "course_id": course_id,
        "topic": topic,
        "co_code": co_code,
        "k_level": k_level,
        "assessment_type": assessment_type,
        "marks": marks,
    }

    user_msg = AIConversationMessage(conversation_id=conversation.id, role="user", content=user_message)
    db.add(user_msg)
    await db.flush()

    batch: Optional[AIQuestionBatch] = None
    if conversation.batch_id:
        batch = (await db.execute(
            select(AIQuestionBatch).where(AIQuestionBatch.id == conversation.batch_id)
        )).scalar_one_or_none()

    draft_questions: List[Question] = []
    if batch:
        draft_questions = list((await db.execute(
            select(Question)
            .where(Question.generation_batch_id == batch.id, Question.status == "draft")
            .order_by(Question.id)
        )).scalars().all())

    history = list((await db.execute(
        select(AIConversationMessage)
        .where(AIConversationMessage.conversation_id == conversation.id)
        .order_by(AIConversationMessage.id)
    )).scalars().all())

    prompt = _build_plan_prompt(history[:-1], draft_questions, user_message, batch)

    try:
        plan = await run_in_threadpool(_call_gemini_plan_sync, prompt)
    except RuntimeError:
        await db.rollback()
        raise

    # 1-based snapshot -- "target_question_number" always resolves against
    # this list, taken before any action in this turn runs.
    snapshot = {i + 1: q for i, q in enumerate(draft_questions)}
    deleted_numbers: set = set()

    summary: List[str] = []

    for action in plan.actions:
        try:
            if action.action == "generate":
                gen_request = _resolve_generate_request(action, batch, turn_context)

                # Same DB re-validation contract as the form-based
                # generator (see validate_academic_mapping in
                # app/services/academic_mapping.py) -- only run when this
                # request actually carries academic context, since a plain
                # subject-only "generate" action (no course/CO/topic set on
                # this turn or inherited from the batch) needs no lookup.
                # A validation failure here (bad course_id/co_code/topic)
                # is caught by the per-action try/except below, same as
                # any other action failure -- it becomes a skipped note in
                # actions_summary instead of aborting the whole turn.
                academic_context = {}
                if gen_request.course_id is not None or gen_request.co_code is not None or gen_request.topic is not None:
                    academic_context = await validate_academic_mapping(db, gen_request, current_user)

                if batch is None:
                    batch = AIQuestionBatch(
                        owner_id=current_user.id,
                        organization_id=current_user.organization_id,
                        subject=gen_request.subject,
                        difficulty=gen_request.difficulty.value,
                        category=gen_request.category or gen_request.subject,
                        question_types=gen_request.question_types,
                        requested_count=gen_request.question_count,
                        generated_count=0,
                        tags=gen_request.tags,
                        # Academic-mapping metadata -- same validated
                        # request values as the form-based generator
                        # stamps onto AIQuestionBatch (see
                        # app/routers/ai_admin.py).
                        course_id=gen_request.course_id,
                        topic=gen_request.topic,
                        co_code=gen_request.co_code,
                        k_level=gen_request.k_level,
                        assessment_type=gen_request.assessment_type,
                        status="generating",
                    )
                    db.add(batch)
                    await db.flush()
                    conversation.batch_id = batch.id

                drafts, skipped = await generate_ai_questions(gen_request, academic_context)
                saved = 0
                for draft in drafts:
                    q = Question(
                        quiz_id=None,
                        owner_id=current_user.id,
                        organization_id=current_user.organization_id,
                        status="draft",
                        generation_batch_id=batch.id,
                        # Same validated-request values as the batch above
                        # -- NOT anything Gemini returned (QuestionCreate
                        # never carries these fields at all).
                        topic=gen_request.topic,
                        co_code=gen_request.co_code,
                        k_level=gen_request.k_level,
                        assessment_type=gen_request.assessment_type,
                        **draft.model_dump(),
                    )
                    db.add(q)
                    saved += 1
                batch.generated_count = (batch.generated_count or 0) + saved
                batch.status = "completed" if not skipped else "partial"
                if saved == 0:
                    batch.status = "failed"
                    batch.error_message = "; ".join(skipped) or "The model returned no usable questions"
                await db.flush()

                summary.append(f"Generated {saved} question{'s' if saved != 1 else ''}")
                if skipped:
                    summary.append(f"Skipped {len(skipped)} question{'s' if len(skipped) != 1 else ''} from that batch")

            elif action.action == "update":
                num = action.target_question_number
                target = snapshot.get(num) if num else None
                if not target or num in deleted_numbers:
                    summary.append(f"Couldn't find question {num} to update")
                    continue
                if not action.instruction:
                    summary.append(f"No change instruction given for question {num}")
                    continue

                existing = _question_to_raw_dict(target)
                new_data = await regenerate_ai_question(
                    existing,
                    action.instruction,
                    category=target.category,
                    difficulty=target.difficulty,
                    tags=list(target.tags or []),
                )
                for field, value in new_data.model_dump().items():
                    if hasattr(target, field):
                        setattr(target, field, value)
                summary.append(f"Updated question {num}")

            elif action.action == "delete":
                num = action.target_question_number
                target = snapshot.get(num) if num else None
                if not target or num in deleted_numbers:
                    summary.append(f"Couldn't find question {num} to delete")
                    continue
                await db.delete(target)
                deleted_numbers.add(num)
                summary.append(f"Deleted question {num}")

            # "none" -- no DB action, reply carries the whole response.

        except Exception as exc:  # a single bad action shouldn't kill the turn
            logger.exception("AI chat action failed: %r", action)
            # A "generate" action that blew up after its batch row was
            # already created/flushed (e.g. Gemini call itself failed)
            # would otherwise leave that batch stuck at status="generating"
            # forever -- same failure bookkeeping as the non-chat generator
            # route in app/routers/ai_admin.py.
            if action.action == "generate" and batch is not None and batch.status == "generating":
                batch.status = "failed"
                batch.error_message = str(exc)
            summary.append(f"Action failed ({action.action}): {exc}")

    reply_text = plan.reply.strip() or "Done."
    assistant_msg = AIConversationMessage(
        conversation_id=conversation.id,
        role="assistant",
        content=reply_text,
        actions_summary=summary,
    )
    db.add(assistant_msg)

    if not conversation.title:
        conversation.title = (user_message.strip()[:80]) or None

    from app.models.quiz import now_ist
    conversation.updated_at = now_ist()

    await db.commit()
    await db.refresh(assistant_msg)
    await db.refresh(user_msg)

    final_questions: List[Question] = []
    if conversation.batch_id:
        final_questions = list((await db.execute(
            select(Question)
            .where(Question.generation_batch_id == conversation.batch_id)
            .order_by(Question.id)
        )).scalars().all())

    return user_msg, assistant_msg, final_questions
