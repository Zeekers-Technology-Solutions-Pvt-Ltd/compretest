"""One-off fix: turn the 36 NEETprep full-mock quizzes into real
"Previous Years" papers (sorted 2026 -> 2007) AND split each one into
Physics / Chemistry / Biology quizzes for the "Subject Test" tab.

Why this is needed
-------------------
publish_neet_quizzes.py tagged every imported NEETprep quiz with
paper_type="full_mock" and left exam_subject_id=None (see that script's
own docstring). But these quizzes ARE literally past-year exam papers
(NEET 2026 down to AIPMT 2007) -- they belong under the "Previous Years"
tab (paper_type="previous_year", Quiz.year set), not "Full Test". And
because exam_subject_id was never set, nothing ever showed up under the
"Subject Test" tab or /exams/neet/{physics,chemistry,biology}.

This script fixes both, using the full per-test data already saved by
the extractor under app/data/neetprep/tests/*.json (46 files -- each has
the exact "sections" boundaries AND each question's original
question_number, which is NOT persisted on the Question row itself, so
this local JSON is the only accurate source for where Physics ends and
Chemistry begins etc.):

  Step 1 (retag as previous-year):
    For every Quiz matching a test JSON (matched by the exact title
    neetprep_import.py builds: f"{test['name']} ({test['exam']})"):
      - paper_type: "full_mock" -> "previous_year"
      - year: parsed from the test's started_at (NOT the raw `year`
        field from NEETprep, which is null or wrong for several tests --
        e.g. AIPMT 2012 has year=2102 in the source data)

  Step 2 (split into subject-wise quizzes):
    For each such quiz, using the matched test's "sections" (e.g.
    [["Physics - Section A", 1], ["Chemistry - Section A", 51], ...]),
    compute which original question_numbers belong to which subject,
    then look up which of THIS quiz's actually-linked questions
    (Question.external_id matches, via QuizQuestion) fall in each
    subject's range. Any question NEETprep never gave a verified answer
    for was already left as draft and unlinked by neetprep_import.py --
    it's correctly skipped here too, same as it's skipped on the full
    test.

    Creates one new Quiz per subject that has >=1 matched question:
      title = "{test name} — {Subject} ({exam})"
      exam_subject_id = the matching ExamSubject (physics/chemistry/biology)
      paper_type = "subject_wise"
      year = same as the retagged source quiz
      audience = "public_catalog", status = "ready" (so it shows immediately)
    Idempotent -- re-running skips a subject quiz that already exists
    (matched by title) and skips a question already linked to it.

    NOTE: these new quizzes are NOT given a public link automatically --
    after --apply, re-run:
        python -m scripts.bulk_generate_public_links --exam-slug neet --apply
    to make them clickable/testable (same as the original 36).

Review the dry-run output first -- it only prints by default. Pass
--apply to actually commit the changes.

Usage:
    python -m scripts.rebuild_neet_catalog             # dry run
    python -m scripts.rebuild_neet_catalog --apply      # actually commits
"""
import argparse
import asyncio
import json
import re
import selectors
from pathlib import Path

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.exam import Exam, ExamSubject
from app.models.quiz import Quiz, Question, QuizQuestion

TEST_DIR = Path("app/data/neetprep/tests")

# Matches a plausible exam year anywhere in NEETprep's started_at string,
# which comes in at least two different formats across these files
# ("2024-05-06T11:30:00+00:00" and "Mon May 06 2024 11:30:00 GMT+0000 ...")
# -- a plain regex is more robust than trying to parse both.
_YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-3]\d)\b")

SUBJECT_LABELS = {"physics": "Physics", "chemistry": "Chemistry", "biology": "Biology"}


def _year_from_started_at(started_at: str | None) -> int | None:
    if not started_at:
        return None
    m = _YEAR_RE.search(started_at)
    return int(m.group(1)) if m else None


def _normalize_subject(section_name: str) -> str | None:
    n = section_name.lower()
    if "physic" in n:
        return "physics"
    if "chemis" in n:
        return "chemistry"
    if "bio" in n:
        return "biology"
    return None


def _subject_ranges(sections, total_questions: int):
    """sections is [[name, start_question], [name, start_question, count], ...]
    (raw NEETprep shape). Returns a sorted list of (start, end, subject)
    inclusive ranges covering 1..total_questions."""
    entries = []
    for section in sections or []:
        if not isinstance(section, (list, tuple)) or len(section) < 2:
            continue
        name, start = section[0], section[1]
        subj = _normalize_subject(str(name))
        if subj and isinstance(start, int):
            entries.append((start, subj))
    entries.sort(key=lambda x: x[0])

    ranges = []
    for i, (start, subj) in enumerate(entries):
        end = entries[i + 1][0] - 1 if i + 1 < len(entries) else total_questions
        ranges.append((start, end, subj))
    return ranges


def _subject_for_question_number(ranges, qn: int) -> str | None:
    for start, end, subj in ranges:
        if start <= qn <= end:
            return subj
    return None


def _load_all_tests():
    """Loads every app/data/neetprep/tests/*.json file. Returns a dict
    keyed by the exact Quiz.title neetprep_import.py would have built for
    it, so quizzes can be matched by title with no fuzzy logic."""
    by_title = {}
    if not TEST_DIR.exists():
        return by_title
    for path in TEST_DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"  WARNING: could not parse {path.name}: {exc}")
            continue
        test = data.get("test") or {}
        title = f"{test.get('name')} ({test.get('exam') or 'NEETprep'})"
        by_title[title] = data
    return by_title


async def run(apply: bool):
    tests_by_title = _load_all_tests()
    print(f"Loaded {len(tests_by_title)} local test file(s) from {TEST_DIR}\n")
    if not tests_by_title:
        print("No test files found -- nothing to do.")
        return

    async with AsyncSessionLocal() as db:
        exam = (await db.execute(select(Exam).where(Exam.slug == "neet"))).scalar_one_or_none()
        if not exam:
            print("No Exam row with slug='neet' found. Run `python -m scripts.seed_exams` first.")
            return

        subj_rows = (await db.execute(
            select(ExamSubject).where(ExamSubject.exam_id == exam.id)
        )).scalars().all()
        exam_subject_by_slug = {s.slug: s for s in subj_rows}
        missing = [s for s in SUBJECT_LABELS if s not in exam_subject_by_slug]
        if missing:
            print(f"WARNING: NEET is missing ExamSubject row(s) for: {missing} -- "
                  f"those subjects will be skipped. Run `python -m scripts.seed_exams`.")

        # ---- Step 1: retag full_mock -> previous_year, backfill year ----
        print("=" * 70)
        print("STEP 1: retagging full-length papers as Previous Years")
        print("=" * 70)

        result = await db.execute(
            select(Quiz).where(Quiz.exam_id == exam.id, Quiz.paper_type == "full_mock")
        )
        source_quizzes = result.scalars().all()
        matched_sources = []  # (quiz, test_json)

        for quiz in source_quizzes:
            data = tests_by_title.get(quiz.title)
            if not data:
                print(f"  SKIP (no local test file matches title): {quiz.title!r}")
                continue
            test = data["test"]
            year = _year_from_started_at(test.get("started_at"))
            print(f"  id={quiz.id:<6} year={year} title={quiz.title!r}")
            if apply:
                quiz.paper_type = "previous_year"
                quiz.year = year
            matched_sources.append((quiz, data))

        if apply:
            await db.commit()
            print(f"\nRetagged {len(matched_sources)} quiz(zes) as paper_type='previous_year'.")
        else:
            print(f"\nDRY RUN -- would retag {len(matched_sources)} quiz(zes). "
                  f"({len(source_quizzes) - len(matched_sources)} unmatched, left alone.)")

        # ---- Step 2: split each into Physics / Chemistry / Biology ----
        print()
        print("=" * 70)
        print("STEP 2: splitting into Subject-Wise quizzes")
        print("=" * 70)

        total_created = 0
        total_linked = 0

        for quiz, data in matched_sources:
            test = data["test"]
            raw_questions = data.get("questions") or []
            total_q = test.get("total_questions") or test.get("num_questions") or len(raw_questions)
            ranges = _subject_ranges(test.get("sections"), total_q)
            if not ranges:
                print(f"  SKIP (no usable sections/subject boundaries): {quiz.title!r}")
                continue

            # Which questions are actually linked (approved, gradable) on
            # this quiz right now -- exactly matches what the full test
            # itself shows, so a subject split never includes a question
            # the full test wouldn't.
            linked_ids = (await db.execute(
                select(QuizQuestion.question_id).where(QuizQuestion.quiz_id == quiz.id)
            )).scalars().all()
            if not linked_ids:
                print(f"  SKIP (no linked/approved questions yet): {quiz.title!r}")
                continue
            q_rows = (await db.execute(
                select(Question).where(Question.id.in_(linked_ids), Question.external_source == "neetprep")
            )).scalars().all()
            ext_to_question = {q.external_id: q for q in q_rows}

            # Bucket this quiz's linked questions by subject, using each
            # question's ORIGINAL question_number from the local test
            # file (not DB order_index, which is compacted and would
            # misalign if any question was left unlinked as a draft).
            buckets: dict[str, list[tuple[int, Question]]] = {"physics": [], "chemistry": [], "biology": []}
            for raw_q in raw_questions:
                question = ext_to_question.get(str(raw_q.get("question_id")))
                if not question:
                    continue
                qn = raw_q.get("question_number")
                if not isinstance(qn, int):
                    continue
                subj = _subject_for_question_number(ranges, qn)
                if subj:
                    buckets[subj].append((qn, question))

            created_here = []
            for subj, items in buckets.items():
                if not items or subj not in exam_subject_by_slug:
                    continue
                items.sort(key=lambda t: t[0])
                subj_title = f"{test.get('name')} — {SUBJECT_LABELS[subj]} ({test.get('exam') or 'NEETprep'})"

                existing = (await db.execute(select(Quiz).where(Quiz.title == subj_title))).scalar_one_or_none()
                if existing:
                    target = existing
                else:
                    scale = len(items) / total_q if total_q else 0
                    duration = max(10, round((quiz.duration_minutes or 0) * scale)) or None
                    target = Quiz(
                        owner_id=quiz.owner_id,
                        organization_id=quiz.organization_id,
                        title=subj_title,
                        description=f"{SUBJECT_LABELS[subj]}-only section of {test.get('name')}, "
                                     f"split from the full paper.",
                        difficulty=quiz.difficulty,
                        subject=quiz.subject,
                        topic=SUBJECT_LABELS[subj],
                        quiz_type="scheduled",
                        audience="public_catalog",
                        is_active=True,
                        instructions="Answer all questions carefully.",
                        duration_minutes=duration,
                        status="ready",
                        passing_percentage=quiz.passing_percentage,
                        max_attempts=quiz.max_attempts,
                        allow_retakes=quiz.allow_retakes,
                        show_results=quiz.show_results,
                        show_answers=quiz.show_answers,
                        show_explanations=quiz.show_explanations,
                        allow_navigation=quiz.allow_navigation,
                        allow_bookmarking=quiz.allow_bookmarking,
                        allow_question_review=quiz.allow_question_review,
                        security_settings={},
                        timezone="Asia/Kolkata",
                        scoring_mode="fixed",
                        exam_id=exam.id,
                        exam_subject_id=exam_subject_by_slug[subj].id,
                        paper_type="subject_wise",
                        year=quiz.year,
                    )
                    db.add(target)
                    if apply:
                        await db.flush()
                    created_here.append(subj_title)
                    total_created += 1

                if apply and target.id:
                    existing_links = set((await db.execute(
                        select(QuizQuestion.question_id).where(QuizQuestion.quiz_id == target.id)
                    )).scalars().all())
                    order_index = len(existing_links) + 1
                    for _, question in items:
                        if question.id in existing_links:
                            continue
                        db.add(QuizQuestion(quiz_id=target.id, question_id=question.id, order_index=order_index))
                        order_index += 1
                        total_linked += 1

            counts = ", ".join(f"{SUBJECT_LABELS[s]}={len(buckets[s])}" for s in buckets if buckets[s])
            print(f"  {quiz.title!r} -> {counts or '(nothing matched)'}"
                  + (f"  [new: {', '.join(created_here)}]" if created_here else ""))

        if apply:
            await db.commit()
            print(f"\nDone. Created {total_created} new subject-wise quiz(zes), "
                  f"linked {total_linked} question(s) total.")
            print("\nNext step -- give the new subject quizzes public links:")
            print("    python -m scripts.bulk_generate_public_links --exam-slug neet --apply")
        else:
            print(f"\nDRY RUN -- would create {total_created} new subject-wise quiz(zes) "
                  f"and link {total_linked} question(s). Re-run with --apply to commit.")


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
