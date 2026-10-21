"""Bulk-generate public share links for public exam-catalog quizzes.

Turns on Quiz.is_public + assigns a Quiz.public_slug (same generation
logic as POST /admin/quizzes/{id}/public-link in app/routers/admin.py --
kept in sync manually since this script talks to the DB directly rather
than going through the API) for every quiz matching the filters below.
Skips quizzes that already have is_public=True and a slug -- safe to
re-run.

By default this targets every audience == 'public_catalog', status ==
'ready' quiz (i.e. everything actually live on /exams/*) across ALL
exams. Narrow it with --exam-slug to do just one exam (e.g. "neet").

Review the dry-run output first -- it only prints by default. Pass
--apply to actually commit the changes.

Usage:
    python -m scripts.bulk_generate_public_links                    # dry run, every published catalog quiz
    python -m scripts.bulk_generate_public_links --exam-slug neet   # dry run, just NEET
    python -m scripts.bulk_generate_public_links --exam-slug neet --apply
"""
import argparse
import asyncio
import secrets
import selectors

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.exam import Exam
from app.models.quiz import Quiz


async def _unique_slug(db) -> str:
    for _attempt in range(5):
        candidate = secrets.token_urlsafe(8).replace("_", "").replace("-", "")[:10]
        exists = (await db.execute(select(Quiz.id).where(Quiz.public_slug == candidate))).scalar_one_or_none()
        if not exists:
            return candidate
    raise RuntimeError("Could not generate a unique public_slug after 5 attempts")


async def run(exam_slug: str | None, apply: bool):
    async with AsyncSessionLocal() as db:
        q = select(Quiz).where(Quiz.audience == "public_catalog", Quiz.status == "ready")

        if exam_slug:
            exam = (await db.execute(select(Exam).where(Exam.slug == exam_slug))).scalar_one_or_none()
            if not exam:
                print(f"No Exam row with slug={exam_slug!r} found.")
                return
            q = q.where(Quiz.exam_id == exam.id)

        quizzes = (await db.execute(q.order_by(Quiz.id))).scalars().all()

        if not quizzes:
            print("No published public-catalog quizzes matched -- nothing to do. "
                  "(Have you run `python -m scripts.publish_neet_quizzes --apply` "
                  "or otherwise set audience='public_catalog', status='ready' yet?)")
            return

        already_linked = [q for q in quizzes if q.is_public and q.public_slug]
        to_link = [q for q in quizzes if not (q.is_public and q.public_slug)]

        print(f"Matched {len(quizzes)} published quiz(zes){f' for exam={exam_slug}' if exam_slug else ''}.")
        print(f"  Already have a public link: {len(already_linked)} (skipped)")
        print(f"  Will get a new/updated public link: {len(to_link)}\n")

        for quiz in to_link:
            print(f"  id={quiz.id:<6} title={quiz.title!r}")
            if apply:
                if not quiz.public_slug:
                    quiz.public_slug = await _unique_slug(db)
                quiz.is_public = True

        if apply:
            await db.commit()
            print(f"\nDone. {len(to_link)} quiz(zes) now have an active public link.")
        else:
            print("\nDRY RUN -- nothing was changed. Re-run with --apply to commit.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exam-slug", default=None, help="Only quizzes tagged to this exam (e.g. 'neet'). Omit for every exam.")
    parser.add_argument("--apply", action="store_true", help="Actually commit the changes (default is dry-run)")
    args = parser.parse_args()
    asyncio.run(
        run(exam_slug=args.exam_slug, apply=args.apply),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )


if __name__ == "__main__":
    main()
