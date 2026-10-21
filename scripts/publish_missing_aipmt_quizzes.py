"""One-off fix: publish_neet_quizzes.py's title filter --
    Quiz.title ILIKE '%(NEETprep)%' OR Quiz.title ILIKE '%(NEET%'
-- never matches a quiz titled "AIPMT 2007 (AIPMT)", "AIPMT 2012 (AIPMT)",
etc. (see _get_or_create_quiz() in app/services/neetprep_import.py --
title = f"{test['name']} ({test['exam']})", and test['exam'] is "AIPMT"
for these). If you ran `python -m scripts.store_neetprep_test --all`,
these AIPMT papers ARE in the Question/Quiz tables, just stuck at
status="draft", audience="all", exam_id=None -- invisible to /exams/neet
and never touched by scripts/rebuild_neet_catalog.py (which only
retags quizzes already tagged paper_type="full_mock").

This is the missing publish step for exactly those quizzes -- same
audience/status/exam_id/paper_type change publish_neet_quizzes.py makes,
just matched by title ending in "(AIPMT)" instead.

After running this with --apply, re-run:
    python -m scripts.rebuild_neet_catalog --apply
so they get retagged to paper_type="previous_year" (year backfilled from
their real exam date) and split into Physics/Chemistry/Biology, then:
    python -m scripts.bulk_generate_public_links --exam-slug neet --apply
to make them clickable.

Usage:
    python -m scripts.publish_missing_aipmt_quizzes            # dry run
    python -m scripts.publish_missing_aipmt_quizzes --apply     # commit
"""
import argparse
import asyncio
import selectors

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.exam import Exam
from app.models.quiz import Quiz

PAPER_TYPE = "full_mock"  # rebuild_neet_catalog.py retags this to previous_year + splits it


async def run(apply: bool):
    async with AsyncSessionLocal() as db:
        exam = (await db.execute(select(Exam).where(Exam.slug == "neet"))).scalar_one_or_none()
        if not exam:
            print("No Exam row with slug='neet' found. Run `python -m scripts.seed_exams` first.")
            return

        result = await db.execute(
            select(Quiz).where(
                Quiz.title.ilike("%(AIPMT)%"),
                Quiz.exam_id.is_(None),
            )
        )
        quizzes = result.scalars().all()

        if not quizzes:
            print("No un-tagged AIPMT quizzes found. Either they're already tagged, "
                  "or they were never imported -- if so, run:\n"
                  "  python -m scripts.store_neetprep_test --all")
            return

        print(f"Found {len(quizzes)} AIPMT quiz(zes) missed by publish_neet_quizzes.py:\n")
        for quiz in quizzes:
            print(f"  id={quiz.id:<6} status={quiz.status:<10} audience={quiz.audience:<16} title={quiz.title!r}")
            if apply:
                quiz.audience = "public_catalog"
                quiz.status = "ready"
                quiz.exam_id = exam.id
                quiz.paper_type = PAPER_TYPE

        if apply:
            await db.commit()
            print(f"\nDone. {len(quizzes)} quiz(zes) published to /exams/neet as paper_type='full_mock'.")
            print("\nNext steps:")
            print("    python -m scripts.rebuild_neet_catalog --apply")
            print("    python -m scripts.bulk_generate_public_links --exam-slug neet --apply")
        else:
            print("\nDRY RUN -- nothing was changed. Re-run with --apply to commit.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Actually commit the changes (default is dry-run)")
    args = parser.parse_args()
    asyncio.run(
        run(apply=args.apply),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )


if __name__ == "__main__":
    main()
