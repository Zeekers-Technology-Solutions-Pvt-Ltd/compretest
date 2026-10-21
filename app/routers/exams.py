"""Public exam catalog — no auth. Backs /exams, /exams/{slug},
/exams/{slug}/quizzes on the frontend. Read-only; exam/subject management
is admin-only (see the /admin/exams routes in app/routers/admin.py).

Only ever returns the shared, platform-wide catalog (Exam.organization_id
IS NULL) -- an organization's own private exam (organization_id set, see
app/models/exam.py) must never appear here, since this router has no
auth at all and is reachable by anyone on the internet."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from typing import List, Optional

from app.database import get_db
from app.models.exam import Exam, ExamSubject
from app.models.quiz import Quiz
from app.schemas.exam import ExamOut, ExamDetailOut
from app.schemas.quiz import QuizOut
from app.services import question_bank

router = APIRouter(prefix="/exams", tags=["Exams"])


@router.get("", response_model=List[ExamOut])
async def list_exams(category: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    q = select(Exam).where(Exam.is_active.is_(True), Exam.organization_id.is_(None)).order_by(Exam.order_index, Exam.name)
    if category:
        q = q.where(Exam.category == category)
    result = await db.execute(q)
    return result.scalars().all()


@router.get("/{slug}", response_model=ExamDetailOut)
async def get_exam(slug: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Exam).options(selectinload(Exam.subjects))
        .where(Exam.slug == slug, Exam.is_active.is_(True), Exam.organization_id.is_(None))
    )
    exam = result.scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")
    return exam


@router.get("/{slug}/quizzes", response_model=List[QuizOut])
async def list_exam_quizzes(
    slug: str,
    subject: Optional[str] = None,   # ExamSubject.slug
    paper_type: Optional[str] = None,
    year: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
):
    """Public, crawlable list of mock tests for one exam -- what
    /exams/{slug}, /exams/{slug}/{subjectSlug}, /exams/{slug}/previous-years
    render. Only quizzes explicitly published to the public catalog
    (audience == 'public_catalog') and currently live (status == 'ready')
    are ever returned here -- an org's private quizzes never leak into
    this even if someone tags them with an exam by mistake."""
    exam = (await db.execute(
        select(Exam).where(Exam.slug == slug, Exam.is_active.is_(True), Exam.organization_id.is_(None))
    )).scalar_one_or_none()
    if not exam:
        raise HTTPException(404, "Exam not found")

    q = select(Quiz).where(
        Quiz.exam_id == exam.id,
        Quiz.audience == "public_catalog",
        Quiz.status == "ready",
    )
    if subject:
        subj = (await db.execute(
            select(ExamSubject).where(ExamSubject.exam_id == exam.id, ExamSubject.slug == subject)
        )).scalar_one_or_none()
        if not subj:
            raise HTTPException(404, "Subject not found for this exam")
        q = q.where(Quiz.exam_subject_id == subj.id)
    if paper_type:
        q = q.where(Quiz.paper_type == paper_type)
    if year:
        q = q.where(Quiz.year == year)

    result = await db.execute(q.order_by(Quiz.year.desc().nulls_last(), Quiz.created_at.desc()))
    quizzes = result.scalars().all()
    counts = await question_bank.count_questions_for_quizzes(db, [quiz.id for quiz in quizzes])
    for quiz in quizzes:
        quiz.question_count = counts.get(quiz.id, 0)
    return quizzes
