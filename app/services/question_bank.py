"""Question Bank membership helpers.

A question's membership in a quiz is tracked by the `quiz_questions` join
table (see QuizQuestion in app/models/quiz.py) -- NOT by Question.quiz_id,
which is kept only as informational "home" metadata. Every place in the
app that needs "this quiz's questions" goes through the helpers here
instead of querying Question.quiz_id directly, so a question added to a
quiz from the Question Bank shows up everywhere a quiz's own questions do
(taking, scoring, grading, analytics, live channels).

To add a question to a quiz:              link_question_to_quiz()
To remove one (without deleting it):       unlink_question_from_quiz()
To get a quiz's questions in order:        list_quiz_questions()
To get just their ids (e.g. random pick):  list_quiz_question_ids()
To get a quiz's question count:            count_quiz_questions()
To persist a new drag-and-drop order:      reorder_quiz_questions()
"""
import random
from typing import List, Optional, Sequence
from uuid import uuid4

from sqlalchemy import select, func, delete, cast
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.quiz import Question, QuizQuestion, QuestionSet, QuestionSetItem, Quiz, AIQuestionBatch


async def list_quiz_questions(
    db: AsyncSession,
    quiz_id: int,
    category: Optional[str] = None,
    difficulty: Optional[str] = None,
    question_type: Optional[str] = None,
    is_active: Optional[bool] = None,
) -> List[Question]:
    """This quiz's questions (own + linked-from-bank), in display order."""
    q = (
        select(Question)
        .join(QuizQuestion, QuizQuestion.question_id == Question.id)
        .where(QuizQuestion.quiz_id == quiz_id)
        .order_by(QuizQuestion.order_index, QuizQuestion.id)
    )
    if category:
        q = q.where(Question.category == category)
    if difficulty:
        q = q.where(Question.difficulty == difficulty)
    if question_type:
        q = q.where(Question.question_type == question_type)
    if is_active is not None:
        q = q.where(Question.is_active == is_active)
    return list((await db.execute(q)).scalars().all())


async def list_quiz_question_ids(
    db: AsyncSession,
    quiz_id: int,
    category_in: Optional[Sequence[str]] = None,
) -> List[int]:
    """Just the ids, in display order -- used by the random-selection /
    quiz-start path, which doesn't need full Question objects up front."""
    q = (
        select(QuizQuestion.question_id)
        .join(Question, Question.id == QuizQuestion.question_id)
        .where(QuizQuestion.quiz_id == quiz_id)
        .order_by(QuizQuestion.order_index, QuizQuestion.id)
    )
    if category_in:
        q = q.where(Question.category.in_(category_in))
    return list((await db.execute(q)).scalars().all())


async def count_quiz_questions(db: AsyncSession, quiz_id: int) -> int:
    return (await db.execute(
        select(func.count(QuizQuestion.id)).where(QuizQuestion.quiz_id == quiz_id)
    )).scalar() or 0


async def count_questions_for_quizzes(db: AsyncSession, quiz_ids: Sequence[int]) -> dict:
    """Question counts for many quizzes in ONE query ({quiz_id: count}).
    Use this instead of calling count_quiz_questions() in a loop -- that is
    one DB round trip per quiz (N+1) and made /exams/{slug}/quizzes take
    7-10s for an exam with a lot of tests."""
    if not quiz_ids:
        return {}
    rows = (await db.execute(
        select(QuizQuestion.quiz_id, func.count(QuizQuestion.id))
        .where(QuizQuestion.quiz_id.in_(list(quiz_ids)))
        .group_by(QuizQuestion.quiz_id)
    )).all()
    return {quiz_id: count for quiz_id, count in rows}


async def next_order_index(db: AsyncSession, quiz_id: int) -> int:
    highest = (await db.execute(
        select(func.max(QuizQuestion.order_index)).where(QuizQuestion.quiz_id == quiz_id)
    )).scalar()
    return (highest if highest is not None else -1) + 1


async def link_question_to_quiz(
    db: AsyncSession,
    quiz_id: int,
    question_id: int,
    order_index: Optional[int] = None,
) -> QuizQuestion:
    """Add a question (new or existing-from-bank) to a quiz. Idempotent --
    returns the existing link if it's already there, matching the
    additive/idempotent style used across this codebase's migrations.
    Does not flush/commit; the caller controls the transaction."""
    existing = (await db.execute(
        select(QuizQuestion).where(QuizQuestion.quiz_id == quiz_id, QuizQuestion.question_id == question_id)
    )).scalar_one_or_none()
    if existing:
        return existing
    if order_index is None:
        order_index = await next_order_index(db, quiz_id)
    link = QuizQuestion(quiz_id=quiz_id, question_id=question_id, order_index=order_index)
    db.add(link)
    await db.flush()
    return link


async def unlink_question_from_quiz(db: AsyncSession, quiz_id: int, question_id: int) -> bool:
    """Detach a question from a quiz (Test Editor's "Remove") without
    deleting it from the bank or any other quiz it's linked into. Returns
    True if a link actually existed and was removed."""
    result = await db.execute(
        delete(QuizQuestion).where(QuizQuestion.quiz_id == quiz_id, QuizQuestion.question_id == question_id)
    )
    return result.rowcount > 0


async def reorder_quiz_questions(db: AsyncSession, quiz_id: int, question_ids: List[int]) -> None:
    """Persist a full new display order for this quiz's questions.
    `question_ids` must be exactly this quiz's current question ids, each
    exactly once. Raises ValueError otherwise -- callers should turn that
    into a 400."""
    links = (await db.execute(
        select(QuizQuestion).where(QuizQuestion.quiz_id == quiz_id)
    )).scalars().all()
    by_question_id = {link.question_id: link for link in links}
    if set(question_ids) != set(by_question_id.keys()):
        raise ValueError("question_ids must include exactly this quiz's questions, each once")
    for index, qid in enumerate(question_ids):
        by_question_id[qid].order_index = index


# ── Question Set generation ─────────────────────────────────────────────
# Draws `num_sets` non-overlapping QuestionSets out of one bank
# (Question.category) following `rules` (unit_tag/difficulty/count).
# "Non-overlapping" is enforced two ways: the candidate-pool query below
# excludes any question already claimed by a QuestionSetItem anywhere (not
# just in this run), and QuestionSetItem.question_id carries a DB-level
# UniqueConstraint as the real guarantee against a race between two
# concurrent generation requests.

async def generate_sets(
    db: AsyncSession,
    owner_id: int,
    bank_category: str,
    rules: List[dict],
    num_sets: int,
    organization_id: int | None = None,
) -> List[QuestionSet]:
    """Each item in `rules` is {"unit_tag": ..., "difficulty": ..., "count": ...}.
    Raises ValueError (callers should turn this into a 400) if any
    unit/difficulty combination doesn't have enough unused questions to
    cover every requested set.
    """
    already_used = select(QuestionSetItem.question_id)

    pools: dict[tuple[str, str], List[int]] = {}
    for rule in rules:
        key = (rule["unit_tag"], rule["difficulty"])
        result = await db.execute(
            select(Question.id).where(
                Question.owner_id == owner_id,
                Question.category == bank_category,
                Question.difficulty == rule["difficulty"],
                Question.is_active == True,  # noqa: E712
                # Drafts (incl. still-unreviewed AI-generated questions)
                # must never be eligible here -- only questions an admin
                # has actually approved should be publishable into a quiz
                # via a Question Set.
                Question.status == "approved",
                cast(Question.tags, JSONB).contains([rule["unit_tag"]]),
                ~Question.id.in_(already_used),
            )
        )
        ids = [row[0] for row in result.all()]
        random.shuffle(ids)
        pools[key] = ids

    for rule in rules:
        key = (rule["unit_tag"], rule["difficulty"])
        needed = rule["count"] * num_sets
        available = len(pools[key])
        if available < needed:
            raise ValueError(
                f"Not enough unused questions for unit '{rule['unit_tag']}' "
                f"difficulty '{rule['difficulty']}': need {needed}, have {available}"
            )

    batch_id = str(uuid4())
    created_sets: List[QuestionSet] = []
    for set_number in range(1, num_sets + 1):
        qset = QuestionSet(
            owner_id=owner_id,
            organization_id=organization_id,
            batch_id=batch_id,
            bank_category=bank_category,
            set_number=set_number,
            rules_snapshot=rules,
        )
        db.add(qset)
        await db.flush()  # assign qset.id for the QuestionSetItem rows below

        for rule in rules:
            key = (rule["unit_tag"], rule["difficulty"])
            chosen, pools[key] = pools[key][: rule["count"]], pools[key][rule["count"] :]
            for question_id in chosen:
                db.add(QuestionSetItem(
                    set_id=qset.id,
                    question_id=question_id,
                    unit_tag=rule["unit_tag"],
                    difficulty=rule["difficulty"],
                ))
        created_sets.append(qset)

    try:
        await db.commit()
    except IntegrityError:
        # A question got claimed by a concurrent generation request between
        # our pre-check and this commit -- surface as a retryable 409
        # rather than a generic 500.
        await db.rollback()
        raise ValueError(
            "One or more questions were claimed by another generation run at the "
            "same time -- please retry."
        )

    for qset in created_sets:
        await db.refresh(qset, attribute_names=["items"])
    return created_sets


async def publish_set_as_quiz(
    db: AsyncSession,
    owner_id: int,
    question_set: QuestionSet,
    title: str,
    scheduled_start=None,
    scheduled_end=None,
    organization_id: int | None = None,
) -> Quiz:
    """Turn a generated QuestionSet into a real, takeable Quiz: creates the
    Quiz, links every item's question via QuizQuestion (so it behaves like
    any other bank-linked question -- taking/scoring/grading/analytics all
    work unchanged), and records the link back on the set."""
    if question_set.quiz_id is not None:
        raise ValueError("This set has already been published as a quiz")

    quiz = Quiz(
        owner_id=owner_id,
        organization_id=organization_id,
        title=title,
        difficulty="medium",  # placeholder -- sets mix difficulties by design
        subject=question_set.bank_category,
        topic=f"{question_set.bank_category} — Set {question_set.set_number}",
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        status="draft",
    )
    db.add(quiz)
    await db.flush()  # assign quiz.id

    for index, item in enumerate(question_set.items):
        db.add(QuizQuestion(quiz_id=quiz.id, question_id=item.question_id, order_index=index))

    question_set.quiz_id = quiz.id
    await db.commit()
    await db.refresh(quiz)
    return quiz


async def publish_batch_as_quiz(
    db: AsyncSession,
    owner_id: int,
    batch: AIQuestionBatch,
    title: str,
    scheduled_start=None,
    scheduled_end=None,
    organization_id: int | None = None,
) -> Quiz:
    """Turn an AI generation batch's APPROVED questions straight into a
    real, takeable Quiz -- the AI Generator page's equivalent of
    publish_set_as_quiz() above, minus the unit_tag/difficulty rule
    machinery (a batch is already one flat pool, not several
    non-overlapping sets). Still-draft questions in the batch are left
    alone -- only ones an admin has actually approved go into the quiz, so
    approving more of the batch later never silently changes an
    already-published quiz.

    Raises ValueError (callers turn this into a 400) if the batch has
    already been published, or has no approved questions to publish.
    """
    if batch.quiz_id is not None:
        raise ValueError("This batch has already been published as a quiz")

    approved = (await db.execute(
        select(Question.id).where(
            Question.generation_batch_id == batch.id,
            Question.status == "approved",
        )
    )).scalars().all()
    if not approved:
        raise ValueError("This batch has no approved questions to publish")

    quiz = Quiz(
        owner_id=owner_id,
        organization_id=organization_id,
        title=title,
        difficulty=batch.difficulty,
        subject=batch.subject,
        topic=batch.topic or batch.subject,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        status="draft",
    )
    db.add(quiz)
    await db.flush()  # assign quiz.id

    for index, question_id in enumerate(approved):
        db.add(QuizQuestion(quiz_id=quiz.id, question_id=question_id, order_index=index))

    batch.quiz_id = quiz.id
    await db.commit()
    await db.refresh(quiz)
    return quiz
