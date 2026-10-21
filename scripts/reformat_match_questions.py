"""One-off maintenance script: reformats already-persisted, still-draft
paper-ingested Questions whose text is a "match the following" /
List-I-List-II style question that was extracted BEFORE the
app/services/paper_extraction.py prompt fix (see rule 16 in
_build_extraction_prompt) started asking Gemini to put each list item on
its own line.

Older extractions flattened the whole question -- intro sentence plus
every List-I/List-II item -- into a single run-on paragraph with no line
breaks at all, so frontendv1/src/components/QuestionText.jsx's MatchTable
renderer never had anything to split on and just printed the raw blob.

This script does NOT call Gemini again and does NOT rewrite/reword
anything -- same "transcription only" boundary as paper_extraction.py
itself. It only inserts newlines at label boundaries that are already
present in the stored text, e.g.:

    "... then (Q) If a = 1 ..."  ->  "... then\n(Q) If a = 1 ..."

Usage:
    python -m scripts.reformat_match_questions            # dry run, prints diffs
    python -m scripts.reformat_match_questions --apply    # writes the changes

Scope, deliberately narrow to keep this safe as a blind DB sweep:
    - status == "draft" only -- an approved question is real, reviewed
      content and is never touched here (same boundary
      paper_persistence.discard_draft_questions already draws).
    - tags contains "source:paper_ocr" -- only paper-ingested questions;
      hand-written or AI-generated questions never go through this.
    - question_text matches the same trigger phrases QuestionText.jsx's
      MATCH_RE looks for -- "match the following", "match each entry",
      or List-I...List-II / Column-I...Column-II.
    - question_text does not already contain a newline -- a question
      that's already been split (extracted after the prompt fix, or
      already hand-fixed) is left alone.

Label-boundary heuristic (LABEL_RE below): a run of whitespace
immediately followed by "(<1-2 digits>)" is always treated as a
list-item boundary -- a bare digit-only label practically never appears
elsewhere in a flattened match question. An alpha label is only treated
as a boundary when it's a single UPPERCASE letter in parens, e.g. "(P)",
"(Q)", "(A)" -- deliberately excluding lowercase, since "(x)", "(y)",
"(t)" are extremely common as function arguments inside the very same
math questions (rule 15 in paper_extraction.py) and splitting on those
would corrupt the intro sentence instead of fixing it.

This means a paper that used lowercase List-I labels like
"(a)/(b)/(c)/(d)" won't be auto-fixed by this script -- it prints a
warning listing any match-flagged row this heuristic couldn't change, so
those can be fixed by hand via the admin Edit button instead of being
silently left broken.
"""
import argparse
import asyncio
import os
import re
import selectors
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select  # noqa: E402

from app.database import AsyncSessionLocal  # noqa: E402
from app.models.quiz import Question  # noqa: E402

# Same trigger phrases as QuestionText.jsx's MATCH_RE (frontendv1/src/
# components/QuestionText.jsx) -- kept in sync deliberately so this
# script only touches questions the frontend would actually try to
# render as a match table.
MATCH_RE = re.compile(
    r"match\s+the\s+following|match\s+each\s+(?:entry|item)|"
    r"list[\s-]*i\b.*list[\s-]*ii\b|column[\s-]*i\b.*column[\s-]*ii\b",
    re.IGNORECASE | re.DOTALL,
)

# Whitespace immediately before a label -> that whitespace becomes a
# newline, keeping the label attached to the text that follows it. See
# module docstring for why the alpha branch is uppercase-only.
LABEL_RE = re.compile(r"[ \t]+(?=\((?:\d{1,2}|[A-Z])\)\s)")


def reformat(text: str) -> str:
    return LABEL_RE.sub("\n", text)


async def _run(apply: bool) -> int:
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(select(Question).where(Question.status == "draft"))
        ).scalars().all()

        candidates = [
            q for q in rows
            if q.tags and "source:paper_ocr" in q.tags
            and q.text and MATCH_RE.search(q.text)
            and "\n" not in q.text
        ]

        if not candidates:
            print("No flattened match-type draft questions found.")
            return 0

        changed = 0
        unchanged_ids = []
        for q in candidates:
            new_text = reformat(q.text)
            if new_text == q.text:
                unchanged_ids.append(q.id)
                continue
            changed += 1
            print(f"\n--- Question #{q.id} (paper_source_id={q.paper_source_id}) ---")
            print("BEFORE:")
            print(f"  {q.text}")
            print("AFTER:")
            for line in new_text.split("\n"):
                print(f"  {line}")
            if apply:
                q.text = new_text

        if apply and changed:
            await db.commit()

        print(
            f"\n{changed} question(s) {'updated' if apply else 'would be updated'} "
            f"out of {len(candidates)} candidate(s)."
        )
        if unchanged_ids:
            print(
                f"{len(unchanged_ids)} candidate(s) matched the trigger phrase but "
                "the label heuristic found nothing to split (likely lowercase "
                f"labels like (a)/(b), or a non-parenthesized label style) -- fix "
                f"these by hand instead: {unchanged_ids}"
            )
        if not apply:
            print("Dry run only -- re-run with --apply to write these changes.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    args = parser.parse_args()

    # psycopg's async driver only speaks to a selector-based event loop --
    # on Windows, asyncio.run()'s default ProactorEventLoop raises
    # "Psycopg cannot use the 'ProactorEventLoop'..." the instant this
    # script tries to connect. app.database's engine is otherwise
    # identical whether this runs under uvicorn or standalone here; the
    # ASGI server happens to already install a selector-compatible loop
    # policy on Windows, a standalone script does not, so this script has
    # to do it explicitly instead.
    if sys.platform == "win32":
        return asyncio.run(
            _run(args.apply),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    return asyncio.run(_run(args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
