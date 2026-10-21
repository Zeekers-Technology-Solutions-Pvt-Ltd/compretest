"""
Read-only diagnostic: look for Question rows whose answer-key fields look
like they were wiped by the result_detail() mutation bug (see the fix in
app/routers/user.py and app/routers/public.py).

This only ever runs SELECTs -- it makes no changes to the database.

Usage (from the project root, with your .env present):
    python check_redacted_questions.py

What it flags:
  - multiple_choice / true_false questions with correct_option IS NULL
    (the create/update API always requires this to be set -- see
    validate_multiple_choice/validate_true_false in
    app/services/question_types.py -- so NULL here is not a valid state
    for a question created normally through the app).
  - multiple_select questions with an empty correct_options list
    (validate_multiple_select requires at least one).
  - short_answer questions with an empty expected_answers list
    (validate_short_answer requires at least one).
  - matching questions with an empty/missing matching_data.correct_mapping
    (validate_matching requires one entry per left item).

A flagged row COULD also be a legitimately incomplete question if it was
inserted by something that bypassed validation (e.g. a manual DB edit, an
older CSV import, or a half-finished admin edit). This script only tells
you WHERE to look -- cross-check flagged rows against your own knowledge
of the quiz/question before assuming corruption, and restore from a
backup if you confirm it.
"""
import os
import sys
import json

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

load_dotenv()

raw_url = os.getenv("DATABASE_URL", "")
if not raw_url:
    print("DATABASE_URL not found in environment / .env")
    sys.exit(1)

# The app rewrites this to postgresql+asyncpg:// for its own async engine;
# psycopg (sync, v3) wants a plain postgresql:// or postgresql+psycopg://.
conn_url = raw_url
for prefix in ("postgresql+asyncpg://", "postgres://"):
    if conn_url.startswith(prefix):
        conn_url = "postgresql://" + conn_url[len(prefix):]
        break
if conn_url.startswith("postgresql+psycopg://"):
    conn_url = "postgresql://" + conn_url[len("postgresql+psycopg://"):]

connect_kwargs = {}
if "sslmode=require" in conn_url:
    conn_url = conn_url.replace("?sslmode=require", "").replace("&sslmode=require", "")
    connect_kwargs["sslmode"] = "require"

QUERY = """
SELECT
    q.id AS question_id,
    q.question_type,
    q.text,
    q.correct_option,
    q.correct_options,
    q.expected_answers,
    q.matching_data,
    q.quiz_id AS home_quiz_id,
    qz.id AS linked_quiz_id,
    qz.title AS linked_quiz_title,
    qz.show_answers
FROM questions q
LEFT JOIN quiz_questions qq ON qq.question_id = q.id
LEFT JOIN quizzes qz ON qz.id = qq.quiz_id
WHERE
    (q.question_type IN ('multiple_choice', 'true_false') AND q.correct_option IS NULL)
    OR (q.question_type = 'multiple_select' AND (q.correct_options = '[]'::json OR q.correct_options IS NULL))
    OR (q.question_type = 'short_answer' AND (q.expected_answers = '[]'::json OR q.expected_answers IS NULL))
    OR (
        q.question_type = 'matching'
        AND (
            q.matching_data IS NULL
            OR q.matching_data = '{}'::json
            OR NOT (q.matching_data ? 'correct_mapping')
            OR q.matching_data->'correct_mapping' = '{}'::jsonb
        )
    )
ORDER BY q.id;
"""

with psycopg.connect(conn_url, row_factory=dict_row, **connect_kwargs) as conn:
    with conn.cursor() as cur:
        cur.execute(QUERY)
        rows = cur.fetchall()

if not rows:
    print("No suspicious rows found. Nothing looks redacted.")
    sys.exit(0)

print(f"Found {len(rows)} question row(s) with a blank/empty answer key.\n")
print("Each block below is one question, sensitivity depends on question_type.")
print("-" * 72)

seen_question_ids = set()
for r in rows:
    if r["question_id"] in seen_question_ids:
        # Question is linked into multiple quizzes -- print once, but note
        # every quiz it's linked into on the same block instead of repeating.
        continue
    seen_question_ids.add(r["question_id"])

    # Gather every quiz this question is linked into, and whether any of
    # them has show_answers off (the condition needed to trigger the bug).
    linked = [x for x in rows if x["question_id"] == r["question_id"]]
    quiz_lines = []
    any_show_answers_off = False
    for l in linked:
        if l["linked_quiz_id"] is None:
            continue
        off = not l["show_answers"]
        any_show_answers_off = any_show_answers_off or off
        quiz_lines.append(f'    - quiz #{l["linked_quiz_id"]} "{l["linked_quiz_title"]}" (show_answers={l["show_answers"]})')

    print(f'Question #{r["question_id"]} [{r["question_type"]}]')
    print(f'  text: {r["text"][:100]!r}')
    print(f'  home_quiz_id: {r["home_quiz_id"]}')
    if quiz_lines:
        print("  linked into:")
        print("\n".join(quiz_lines))
    else:
        print("  linked into: (not currently linked to any quiz)")
    print(f'  correct_option={r["correct_option"]!r}  correct_options={r["correct_options"]!r}')
    print(f'  expected_answers={r["expected_answers"]!r}')
    print(f'  matching_data={json.dumps(r["matching_data"])[:150]}')
    if any_show_answers_off:
        print("  \u26a0 at least one linked quiz has 'Show Correct Answers' OFF -- consistent with the bug")
    print("-" * 72)

print(
    "\nIf any of these look like real questions that should have an answer key\n"
    "(rather than unfinished drafts), restore correct_option/correct_options/\n"
    "expected_answers/matching_data for that row from a backup, or re-enter\n"
    "the correct answer via the admin UI."
)
