"""
Read-only diagnostic: for a single paper's questions, print size/shape
metrics for every JSON/text field on the Question row so we can spot
whichever field is pathologically large and freezing the review UI.

This only ever runs a SELECT -- it makes no changes to the database.

Usage (from the project root, with your .env present):
    python diagnose_paper49.py [paper_id]

Defaults to paper_id=49 if not given.
"""
import os
import sys
import json

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

load_dotenv()

PAPER_ID = int(sys.argv[1]) if len(sys.argv) > 1 else 49

raw_url = os.getenv("DATABASE_URL", "")
if not raw_url:
    print("DATABASE_URL not found in environment / .env")
    sys.exit(1)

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
    id, question_type, order_index, text, options, correct_option,
    correct_options, expected_answers, matching_data, tags,
    explanation, correct_feedback, incorrect_feedback
FROM questions
WHERE paper_source_id = %s
ORDER BY order_index, id;
"""

with psycopg.connect(conn_url, row_factory=dict_row, **connect_kwargs) as conn:
    with conn.cursor() as cur:
        cur.execute(QUERY, (PAPER_ID,))
        rows = cur.fetchall()

if not rows:
    print(f"No questions found for paper_source_id={PAPER_ID}.")
    sys.exit(0)

print(f"Paper {PAPER_ID}: {len(rows)} question row(s)\n")


def jlen(v):
    """char length if this were serialized as JSON, else 0/len for lists/str."""
    if v is None:
        return 0
    try:
        return len(json.dumps(v))
    except TypeError:
        return len(str(v))


def count(v):
    if isinstance(v, (list, dict)):
        return len(v)
    return 0


rows_sorted = sorted(rows, key=lambda r: jlen(r.get("options")), reverse=True)

print(f"{'id':>6} {'type':<16} {'#opt':>5} {'opt_json_len':>13} {'text_len':>9} "
      f"{'expl_len':>9} {'#tags':>6} {'expans_len':>10} {'match_len':>10}")
print("-" * 100)
for r in rows_sorted:
    print(
        f"{r['id']:>6} {str(r['question_type']):<16} "
        f"{count(r['options']):>5} {jlen(r['options']):>13} "
        f"{len(r['text'] or ''):>9} {len(r['explanation'] or ''):>9} "
        f"{count(r['tags']):>6} {jlen(r['expected_answers']):>10} "
        f"{jlen(r['matching_data']):>10}"
    )

print("\nTop offender (largest options JSON):")
top = rows_sorted[0]
print(f"  question id={top['id']}  type={top['question_type']}  #options={count(top['options'])}")
opts = top["options"] or []
if isinstance(opts, list):
    for i, o in enumerate(opts):
        s = json.dumps(o)
        flag = "  <-- huge" if len(s) > 2000 else ""
        print(f"    [{i}] len={len(s)}{flag}  preview={s[:120]!r}")

# --- ad-hoc addition: dump raw text for a specific question (or all
# 'matching'-type / "Match List" questions) so we can see exactly what
# the extractor stored, before deciding if the bug is in extraction
# (backend) or column-classification (frontend). ---
print("\n\n=== Raw text for matching-type / 'Match List' questions ===")
for r in rows:
    if r["question_type"] == "matching" or "match" in (r["text"] or "").lower():
        print(f"\n--- question id={r['id']}  type={r['question_type']} ---")
        print(repr(r["text"]))
        print("options:", r["options"])
        print("matching_data:", r["matching_data"])
