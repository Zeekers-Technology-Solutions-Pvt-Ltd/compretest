"""One-off seed for the exam taxonomy. Run with:
    python -m scripts.seed_exams
Safe to re-run -- skips any exam slug that already exists.

NOTE: adjust the AsyncSessionLocal import below to match whatever your
app/database.py actually names its async session factory -- this is a
guess based on common FastAPI convention.
"""
import asyncio
import selectors
from app.database import AsyncSessionLocal
from app.models.exam import Exam, ExamSubject, ExamCategoryEnum
from sqlalchemy import select

EXAMS = [
    # (slug, name, full_name, category, subjects)
    ("jee", "JEE", "Joint Entrance Examination", "education", ["physics", "chemistry", "mathematics"]),
    # Distinct from the generic "jee" entry above -- JEE Advanced is a
    # separate exam (jeeadv.ac.in) from JEE Main, and its slug must match
    # ADAPTERS's key in app/services/exam_sources/__init__.py exactly, or
    # GET /admin/papers/auto-import/sources will never list it and the
    # "Automatic Official Import" panel stays hidden/unusable.
    ("jee-advanced", "JEE Advanced", "Joint Entrance Examination (Advanced)", "education", ["physics", "chemistry", "mathematics"]),
    ("neet", "NEET", "National Eligibility cum Entrance Test", "education", ["physics", "chemistry", "biology"]),
    ("cuet", "CUET", "Common University Entrance Test", "education", []),
    ("gate", "GATE", "Graduate Aptitude Test in Engineering", "education", []),
    ("nimcet", "NIMCET", "NIT MCA Common Entrance Test", "education", ["mathematics", "computer-awareness", "aptitude"]),
    ("cat", "CAT", "Common Admission Test", "education", ["quant", "verbal", "logical-reasoning"]),
    ("clat", "CLAT", "Common Law Admission Test", "education", []),
    ("tancet", "TANCET", "Tamil Nadu Common Entrance Test", "education", []),
    ("tnpsc", "TNPSC", "Tamil Nadu Public Service Commission", "government", []),
    ("upsc", "UPSC", "Union Public Service Commission", "government", ["prelims-gs", "csat"]),
    ("ssc", "SSC", "Staff Selection Commission", "government", []),
    ("ibps", "IBPS", "Institute of Banking Personnel Selection", "government", ["quant", "reasoning", "english"]),
    ("sbi", "SBI", "SBI Bank Exams", "government", []),
    ("rrb", "RRB", "Railway Recruitment Board", "government", []),
    ("tet-trb", "TET/TRB", "Teacher Eligibility Test / Teacher Recruitment Board", "government", []),
]


async def seed():
    async with AsyncSessionLocal() as db:
        for order, (slug, name, full_name, category, subjects) in enumerate(EXAMS):
            existing = (await db.execute(select(Exam).where(Exam.slug == slug))).scalar_one_or_none()
            if existing:
                print(f"skip (exists): {slug}")
                continue
            exam = Exam(
                slug=slug, name=name, full_name=full_name,
                category=ExamCategoryEnum(category), order_index=order,
            )
            db.add(exam)
            await db.flush()
            for s_order, s_slug in enumerate(subjects):
                db.add(ExamSubject(
                    exam_id=exam.id, slug=s_slug,
                    name=s_slug.replace("-", " ").title(),
                    order_index=s_order,
                ))
            print(f"created: {slug}")
        await db.commit()


if __name__ == "__main__":
    # Windows' default ProactorEventLoop can't run psycopg's async driver --
    # same SelectorEventLoop workaround as selector_event_loop() in
    # app/main.py, applied here via loop_factory since this script runs
    # standalone rather than under uvicorn.
    asyncio.run(seed(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
