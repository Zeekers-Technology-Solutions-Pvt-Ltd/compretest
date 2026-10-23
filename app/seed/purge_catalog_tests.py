"""
Remove unwanted public-catalog tests (e.g. the 100+ NEET tests that appear on
/exams in a fresh local database).

SAFE BY DEFAULT: with no flags it only LISTS what it would delete.

Usage (inside the backend container / env with DATABASE_URL set):
    python -m app.seed.purge_catalog_tests                      # dry run, all catalog tests
    python -m app.seed.purge_catalog_tests --source neetprep    # only tests imported from NEETprep
    python -m app.seed.purge_catalog_tests --title-like NEET    # only titles containing "NEET"
    python -m app.seed.purge_catalog_tests --source neetprep --yes   # actually delete

A "catalog test" is a Quiz with audience == 'public_catalog' (what
GET /exams/{slug}/quizzes serves). Tests that students have already
attempted are SKIPPED (their attempts would be destroyed) and listed so you
can handle them from Admin -> Manage Quizzes.
"""

import argparse
import asyncio
import selectors

from sqlalchemy import delete, func, select

from app.database import AsyncSessionLocal
from app.models.quiz import Quiz, QuizQuestion

try:  # attempts table name differs between versions -- import defensively
    from app.models.quiz import QuizAttempt as Attempt
except Exception:  # pragma: no cover
    Attempt = None


async def main(args):
    async with AsyncSessionLocal() as db:
        q = select(Quiz).where(Quiz.audience == "public_catalog")
        if args.source:
            q = q.where(Quiz.external_source == args.source)
        if args.title_like:
            q = q.where(Quiz.title.ilike(f"%{args.title_like}%"))
        quizzes = (await db.execute(q.order_by(Quiz.id))).scalars().all()

        print(f"Matched {len(quizzes)} catalog test(s).")
        deletable, skipped = [], []
        for quiz in quizzes:
            attempts = 0
            if Attempt is not None:
                attempts = (await db.execute(
                    select(func.count()).select_from(Attempt).where(Attempt.quiz_id == quiz.id)
                )).scalar() or 0
            (skipped if attempts else deletable).append((quiz, attempts))

        for quiz, _ in deletable[:20]:
            print(f"  - #{quiz.id}  {quiz.title}")
        if len(deletable) > 20:
            print(f"  ... and {len(deletable) - 20} more")
        for quiz, n in skipped:
            print(f"  ! SKIP #{quiz.id} {quiz.title} ({n} attempt(s) on record)")

        if not args.yes:
            print("\nDry run only. Re-run with --yes to delete the "
                  f"{len(deletable)} test(s) listed as deletable.")
            return

        for quiz, _ in deletable:
            await db.execute(delete(QuizQuestion).where(QuizQuestion.quiz_id == quiz.id))
            await db.delete(quiz)
        await db.commit()
        print(f"\n✅ Deleted {len(deletable)} test(s). Questions stay in the Question Bank.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", help="only quizzes whose external_source matches (e.g. neetprep, mpcashews)")
    ap.add_argument("--title-like", help="only quizzes whose title contains this text")
    ap.add_argument("--yes", action="store_true", help="really delete (default is a dry run)")
    asyncio.run(
        main(ap.parse_args()),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )
