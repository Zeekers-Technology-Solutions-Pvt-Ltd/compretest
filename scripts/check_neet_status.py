"""Read-only diagnostic: prints the exact state of every NEET catalog
quiz -- paper_type, year, exam_subject_id, and whether it's actually
takeable (is_public + public_slug). Run this any time "still not
testable" comes up; it tells you which of the three things is missing
instead of guessing.

Usage:
    python -m scripts.check_neet_status
"""
import asyncio
import selectors

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.exam import Exam
from app.models.quiz import Quiz


async def run():
    async with AsyncSessionLocal() as db:
        exam = (await db.execute(select(Exam).where(Exam.slug == "neet"))).scalar_one_or_none()
        if not exam:
            print("No Exam row with slug='neet' found.")
            return

        quizzes = (await db.execute(
            select(Quiz).where(Quiz.exam_id == exam.id).order_by(Quiz.paper_type, Quiz.year.desc().nulls_last())
        )).scalars().all()

        if not quizzes:
            print("No quizzes tagged to the neet Exam row at all.")
            return

        by_type = {}
        for q in quizzes:
            by_type.setdefault(q.paper_type or "(none)", []).append(q)

        for paper_type, items in by_type.items():
            print(f"\n=== paper_type={paper_type} ({len(items)}) ===")
            for q in items:
                takeable = "TESTABLE" if (q.is_public and q.public_slug) else "NOT TESTABLE (no public link)"
                catalog_ready = "catalog-ready" if (q.audience == "public_catalog" and q.status == "ready") else f"audience={q.audience} status={q.status}"
                print(
                    f"  id={q.id:<6} year={str(q.year):<6} subj_id={str(q.exam_subject_id):<6} "
                    f"{catalog_ready:<28} {takeable:<32} {q.title!r}"
                )

        no_link = [q for q in quizzes if not (q.is_public and q.public_slug)]
        no_subject = [q for q in quizzes if q.paper_type == "subject_wise" and not q.exam_subject_id]
        print(f"\nSummary: {len(quizzes)} total | {len(no_link)} missing a public link | "
              f"{len(no_subject)} subject_wise quizzes missing exam_subject_id")


def main():
    asyncio.run(run(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))


if __name__ == "__main__":
    main()
