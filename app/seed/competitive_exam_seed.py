"""
Seed a ready-to-take quiz from the sample competitive-exam extraction file
(app/seed/sample_extracted_questions.json).

This does two different things depending on what's known about each
question, mirroring how the real paper-ingestion pipeline
(app/services/paper_persistence.py) treats "verified" vs "needs review"
content:

  1. Questions with a known correct answer (ANSWER_KEY below) are created
     as normal, gradable Question rows (question_type="multiple_choice",
     status="approved") and linked into a real Quiz via QuizQuestion --
     you can log in and actually take this quiz.

  2. Questions with no reliable answer (needs_review=true in the sample
     file, e.g. the illegible-diagram question) are created as
     status="draft", correct_option=None, tags=["source:paper_ocr",
     "needs_review", ...] and left UNLINKED from any quiz -- exactly like
     a real paper_ocr batch would leave them for admin review, per
     build_question_kwargs() in app/services/paper_persistence.py. They
     will show up in the Question Bank but never appear on a live quiz
     with a guessed answer.

Idempotent -- safe to re-run (matches every other file in app/seed/):
re-running updates nothing and creates nothing new if the quiz and its
questions already exist.

Usage:
    python -m app.seed.competitive_exam_seed
"""
import asyncio
import json
import selectors
from pathlib import Path

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.quiz import DifficultyLevel, Question, Quiz, QuizQuestion

SAMPLE_FILE = Path(__file__).parent / "sample_extracted_questions.json"

QUIZ_TITLE = "Competitive Exam Practice - Sample"

# Correct option index (0-based, into the extracted `options` list) for
# every question_number this seed knows the answer to. Deliberately kept
# OUT of sample_extracted_questions.json itself -- that file mirrors the
# real ExtractedQuestion schema, which never carries an answer (see
# app/schemas/paper_extraction.py's module docstring: "do not assume an
# answer is correct"). This mapping is this seed script's own addition,
# same role a real official answer key PDF would play during actual paper
# ingestion (see Question.answer_source == "official_key").
ANSWER_KEY = {
    1: 1,  # constant acceleration under constant force
    2: 2,  # isothermal -> temperature constant
    3: 0,  # (i)-R, (ii)-P, (iii)-Q
    4: 2,  # dihybrid cross -> 9:3:3:1
    5: 1,  # perpendicular distance from (3,4) to 3x+4y-10=0 is 3
    # question 6 intentionally has no entry -- illegible/needs_review,
    # see the module docstring above.
}


def _load_sample_questions() -> list[dict]:
    with open(SAMPLE_FILE, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data["questions"]


async def _get_or_create_quiz(session) -> Quiz:
    result = await session.execute(select(Quiz).where(Quiz.title == QUIZ_TITLE))
    quiz = result.scalar_one_or_none()
    if quiz:
        return quiz

    quiz = Quiz(
        title=QUIZ_TITLE,
        description="Sample mixed-subject practice set seeded from sample_extracted_questions.json.",
        difficulty=DifficultyLevel.medium,
        subject="Mixed",
        topic="Sample Paper",
        quiz_type="scheduled",
        audience="all",
        is_active=True,
        instructions="Answer all questions. No negative marking on this sample set.",
        duration_minutes=15,
        status="ready",
        passing_percentage=40,
        max_attempts=3,
        allow_retakes=True,
        randomize_questions=False,
        randomize_answers=False,
        show_results=True,
        show_answers=True,
        show_explanations=True,
        instant_feedback=False,
        allow_navigation=True,
        allow_bookmarking=True,
        allow_question_review=True,
        security_settings={},
        timezone="Asia/Kolkata",
        scoring_mode="fixed",
        time_bonus=0,
        time_penalty=0,
        show_leaderboard=False,
        join_policy="open",
        is_public=False,
    )
    session.add(quiz)
    await session.flush()
    return quiz


async def _get_or_create_question(session, quiz: Quiz, data: dict, order_index: int) -> tuple[Question, bool]:
    """Returns (question, created). Matches on (text, category) so
    re-running this seed against the same sample file never duplicates
    rows -- same signature-matching spirit as
    paper_persistence.is_duplicate(), simplified since this is a fixed,
    known sample file rather than a re-parseable LLM extraction."""
    result = await session.execute(
        select(Question).where(
            Question.text == data["question_text"],
            Question.category == data["subject"],
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        return existing, False

    qnum = data["question_number"]
    options = [opt["text"] for opt in data["options"]]
    answer_index = ANSWER_KEY.get(qnum)

    tags = ["source:paper_ocr"]
    if data.get("needs_review"):
        tags.append("needs_review")
    if data.get("has_diagram"):
        tags.append("has_diagram")
    if data.get("verified_with_image"):
        tags.append("image_verified")

    if answer_index is not None:
        # Verified question -- gradable and quiz-linkable.
        question = Question(
            quiz_id=quiz.id,          # "home" quiz, informational only
            text=data["question_text"],
            options=options,
            correct_option=answer_index,
            explanation=None,
            question_type="multiple_choice",
            points=1,
            tags=tags,
            category=data["subject"],
            topic=data.get("chapter"),
            difficulty=data.get("difficulty") or "medium",
            is_active=True,
            status="approved",
            answer_source="manual",
            confidence_score=data.get("confidence_score"),
            source_page_start=data.get("source_page_start"),
            source_page_end=data.get("source_page_end"),
            order_index=order_index,
        )
    else:
        # Needs review -- created as an unlinked draft, no answer
        # asserted. Same shape as build_question_kwargs() in
        # app/services/paper_persistence.py for a real paper_ocr batch.
        question = Question(
            quiz_id=None,
            text=data["question_text"],
            options=options,
            correct_option=None,
            question_type="multiple_choice",
            points=1,
            tags=tags,
            category=data["subject"],
            topic=data.get("chapter"),
            difficulty=data.get("difficulty"),
            is_active=True,
            status="draft",
            answer_source="manual",
            confidence_score=data.get("confidence_score"),
            source_page_start=data.get("source_page_start"),
            source_page_end=data.get("source_page_end"),
            order_index=qnum or 0,
        )

    session.add(question)
    await session.flush()
    return question, True


async def _link_question_to_quiz(session, quiz: Quiz, question: Question, order_index: int) -> None:
    result = await session.execute(
        select(QuizQuestion).where(
            QuizQuestion.quiz_id == quiz.id,
            QuizQuestion.question_id == question.id,
        )
    )
    if result.scalar_one_or_none():
        return
    session.add(QuizQuestion(quiz_id=quiz.id, question_id=question.id, order_index=order_index))


async def seed_competitive_exam_sample():
    questions_data = _load_sample_questions()

    async with AsyncSessionLocal() as session:
        try:
            quiz = await _get_or_create_quiz(session)

            created_count = 0
            linked_count = 0
            draft_only_count = 0
            order_index = 1

            for data in questions_data:
                question, created = await _get_or_create_question(session, quiz, data, order_index)
                if created:
                    created_count += 1

                if question.status == "approved":
                    await _link_question_to_quiz(session, quiz, question, order_index)
                    linked_count += 1
                    order_index += 1
                else:
                    draft_only_count += 1

            await session.commit()

            print("=" * 50)
            print("COMPETITIVE EXAM SAMPLE SEED COMPLETED")
            print("=" * 50)
            print(f"Quiz: {quiz.title!r} (id={quiz.id})")
            print(f"Questions created this run: {created_count}")
            print(f"Questions linked to quiz (gradable): {linked_count}")
            print(f"Questions left as unlinked drafts (needs_review): {draft_only_count}")

        except Exception as exc:
            await session.rollback()
            print("SEED FAILED")
            print(exc)
            raise


if __name__ == "__main__":
    asyncio.run(
        seed_competitive_exam_sample(),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )
