"""One-off fix: publish NEETprep-imported quizzes to the public /exams/neet
catalog.

Why this is needed
-------------------
app/services/neetprep_import.py._get_or_create_quiz() deliberately creates
every imported quiz with:
    status="draft"       -- admin must review before it's live
    audience="all"        -- never "public_catalog"
    exam_id=None           -- never tagged to the Exam row
    exam_subject_id=None
    paper_type=None

GET /exams/{slug}/quizzes (app/routers/exams.py) only ever returns rows
where:
    Quiz.exam_id == exam.id
    Quiz.audience == "public_catalog"
    Quiz.status == "ready"

...and the frontend (frontendv1/src/app/exams/[examSlug]/page.jsx) groups
whatever it gets back by Quiz.paper_type (full_mock / subject_wise /
previous_year / predicted / ai_generated) into tabs -- a quiz with
paper_type=None never gets a tab to render in, so paper_type also has to
be set, not just the three columns above.

This script finds every quiz created by the NEETprep importer (title ends
with "(NEET...)" or "(NEETprep)" -- see neetprep_import.py's
`title = f"{test['name']} ({test.get('exam') or 'NEETprep'})"`) that isn't
tagged to an Exam yet, and:
  1. Sets audience="public_catalog"
  2. Sets status="ready"
  3. Sets exam_id to the "neet" Exam row's id
  4. Sets paper_type="full_mock" (change PAPER_TYPE below if your tests are
     actually subject-wise / previous-year / etc.)
  5. Leaves exam_subject_id alone -- set manually per-quiz if you want
     individual tests split under the Physics/Chemistry/Biology subject
     tabs instead of all landing in "Full Test"

Review the dry-run output first -- it only prints by default. Pass --apply
to actually commit the changes.

Usage:
    python -m scripts.publish_neet_quizzes            # dry run, prints what would change
    python -m scripts.publish_neet_quizzes --apply     # actually commits
"""
import argparse
import asyncio
import selectors

from sqlalchemy import select, or_

from app.database import AsyncSessionLocal
from app.models.exam import Exam
from app.models.quiz import Quiz

# Change this if your imported NEETprep tests are actually subject-wise
# or previous-year papers rather than full mock tests.
PAPER_TYPE = "full_mock"


async def run(apply: bool):
    async with AsyncSessionLocal() as db:
        exam = (await db.execute(select(Exam).where(Exam.slug == "neet"))).scalar_one_or_none()
        if not exam:
            print("No Exam row with slug='neet' found. Run `python -m scripts.seed_exams` first.")
            return

        result = await db.execute(
            select(Quiz).where(
                or_(
                    Quiz.title.ilike("%(NEETprep)%"),
                    Quiz.title.ilike("%(NEET%"),
                ),
                Quiz.exam_id.is_(None),
            )
        )
        quizzes = result.scalars().all()

        if not quizzes:
            print("No un-tagged NEETprep-imported quizzes found. "
                  "Either they're already tagged, or your quiz titles "
                  "don't match the NEETprep naming pattern -- check "
                  "manually with a broader query if this looks wrong.")
            return

        print(f"Found {len(quizzes)} quiz(zes) to publish to /exams/neet:\n")
        for quiz in quizzes:
            print(f"  id={quiz.id:<6} status={quiz.status:<10} audience={quiz.audience:<16} title={quiz.title!r}")
            if apply:
                quiz.audience = "public_catalog"
                quiz.status = "ready"
                quiz.exam_id = exam.id
                quiz.paper_type = PAPER_TYPE

        if apply:
            await db.commit()
            print(f"\nDone. {len(quizzes)} quiz(zes) committed with "
                  f"audience='public_catalog', status='ready', exam_id={exam.id}, "
                  f"paper_type='{PAPER_TYPE}'.")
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
