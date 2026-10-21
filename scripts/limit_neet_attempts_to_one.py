"""One-off fix: limit every NEET public-catalog quiz to a single attempt
per guest (no login/registration required -- name+email at the gate is
only used to key the one-attempt cap, see guest_attempt_stats() in
app/routers/public.py).

Why this is needed
-------------------
neetprep_import.py's _get_or_create_quiz() creates every imported quiz
with max_attempts=3, allow_retakes=True (reasonable defaults for an
admin's own practice quizzes, not for a public one-shot mock exam). The
subject-wise splits created by rebuild_neet_catalog.py copied those same
values from their source quiz, so this affects all 181 NEET catalog
quizzes (both the full papers and every Physics/Chemistry/Biology split).

effective_max in guest_attempt_stats() (app/routers/public.py) is:
    quiz.max_attempts if quiz.allow_retakes else 1
so setting allow_retakes=False is enough on its own -- max_attempts is
set to 1 too here anyway, so the intent is unambiguous no matter which
field a future code change ends up reading.

Review the dry-run output first -- it only prints by default. Pass
--apply to actually commit the changes.

Usage:
    python -m scripts.limit_neet_attempts_to_one            # dry run
    python -m scripts.limit_neet_attempts_to_one --apply     # commit
"""
import argparse
import asyncio
import selectors

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.exam import Exam
from app.models.quiz import Quiz


async def run(apply: bool):
    async with AsyncSessionLocal() as db:
        exam = (await db.execute(select(Exam).where(Exam.slug == "neet"))).scalar_one_or_none()
        if not exam:
            print("No Exam row with slug='neet' found.")
            return

        result = await db.execute(
            select(Quiz).where(
                Quiz.exam_id == exam.id,
                Quiz.audience == "public_catalog",
            )
        )
        quizzes = result.scalars().all()

        if not quizzes:
            print("No public-catalog NEET quizzes found.")
            return

        already_one = [q for q in quizzes if q.max_attempts == 1 and not q.allow_retakes]
        to_fix = [q for q in quizzes if not (q.max_attempts == 1 and not q.allow_retakes)]

        print(f"Found {len(quizzes)} NEET catalog quiz(zes).")
        print(f"  Already limited to 1 attempt: {len(already_one)} (skipped)")
        print(f"  Will be changed to 1 attempt: {len(to_fix)}\n")

        for quiz in to_fix:
            print(f"  id={quiz.id:<6} max_attempts={quiz.max_attempts} allow_retakes={quiz.allow_retakes} -> 1/False   {quiz.title!r}")
            if apply:
                quiz.max_attempts = 1
                quiz.allow_retakes = False

        if apply:
            await db.commit()
            print(f"\nDone. {len(to_fix)} quiz(zes) now allow exactly 1 attempt per guest email, no login required.")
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
