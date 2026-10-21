"""Read-only diagnostic: dumps the exact current text (with newlines made
visible) for every paper-ingested match/List-I-List-II question, then
simulates the FULL current frontendv1/src/components/QuestionText.jsx
pipeline against it -- including recoverFlattenedLineBreaks() (both the
List-I/List-II recovery AND the rule-17 sequential-sub-step recovery),
and MatchTable's continuation-line handling for a step sequence nested
inside a single List-I entry -- so this script's verdict actually
matches what the browser will render. Does NOT modify anything.

    python -m scripts.inspect_match_questions
"""
import asyncio
import os
import re
import selectors
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select  # noqa: E402

from app.database import AsyncSessionLocal  # noqa: E402
from app.models.quiz import Question  # noqa: E402

# Every regex/algorithm below is kept byte-for-byte in sync with
# QuestionText.jsx -- if you change one there, change it here too, or
# this script's verdict stops meaning anything.
MATCH_RE = re.compile(
    r"match\s+the\s+following|match\s+each\s+(?:entry|item)|"
    r"list[\s-]*i\b.*list[\s-]*ii\b|column[\s-]*i\b.*column[\s-]*ii\b",
    re.IGNORECASE | re.DOTALL,
)
ALPHA_LIST_RE = re.compile(r"^\([A-Za-z]\)")
NUMBER_COL_RE = re.compile(r"^(?:\d+\.\s|\(\d+\))")
# Lowercase-roman-numeral step label -- "i)", "ii)", ... "x)" -- rendered
# via RomanList same as the uppercase-plus-period "I."/"II." convention,
# see isRomanLine()/LOWERCASE_ROMAN_STEP_RE in QuestionText.jsx.
LOWERCASE_ROMAN_STEP_RE = re.compile(
    r"^\(?(i|ii|iii|iv|v|vi|vii|viii|ix|x)\)", re.IGNORECASE
)
ROMAN_LINE_RE = re.compile(r"^(?=[IVXLCDM]+\.)[IVXLCDM]+\.\s")

_NO_SPLIT_FNS = (
    "sqrt|sin|cos|tan|cot|sec|csc|log|ln|lim|exp|root|mod|gcd|lcm|det|arg|deg|rad|max|min"
)
# Python's `re` only allows fixed-width lookbehind, unlike JS's, so this
# is implemented as a manual scan (see recover_flattened_line_breaks)
# instead of a literal port of QuestionText.jsx's *_BOUNDARY_RE regexes
# -- the *behaviour* matches exactly, just not the regex syntax.
_NO_SPLIT_RE = re.compile(r"(?:" + _NO_SPLIT_FNS + r")$", re.IGNORECASE)
_MATCH_LABEL_LOOKAHEAD_RE = re.compile(r"\((?:\d{1,2}|[A-Z])\)")
# Rule 17's sequential-sub-step boundary -- lowercase roman numerals
# only, never bare lettered labels ("a)"/"b)") -- see STEP_LABEL_RE /
# STEP_LABEL_BOUNDARY_RE in QuestionText.jsx for why.
_STEP_LABEL_FINDALL_RE = re.compile(
    r"\b(i|ii|iii|iv|v|vi|vii|viii|ix|x)\)", re.IGNORECASE
)
_STEP_LABEL_LOOKAHEAD_RE = re.compile(
    r"\b(?:i|ii|iii|iv|v|vi|vii|viii|ix|x)\)", re.IGNORECASE
)


def _insert_breaks_before(text: str, lookahead_re: "re.Pattern[str]") -> str:
    """For every position where `lookahead_re` matches and the text
    immediately before that position doesn't end in a known math-function
    name, insert a newline there (consuming any run of horizontal
    whitespace/already-appended output immediately before it). Shared
    implementation for both the List-I/List-II and the sequential-sub-step
    boundary passes -- same as QuestionText.jsx applying each *_BOUNDARY_RE
    independently to the same original text.
    """
    out = []
    i = 0
    n = len(text)
    while i < n:
        m = lookahead_re.match(text, i)
        if m and not _NO_SPLIT_RE.search(text[:i]):
            while out and out[-1] in " \t":
                out.pop()
            out.append("\n")
            out.append(text[i])
            i += 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def recover_flattened_line_breaks(text: str) -> str:
    """Python port of QuestionText.jsx's recoverFlattenedLineBreaks() --
    applies the List-I/List-II label-boundary recovery (rule 16) and the
    sequential-sub-step boundary recovery (rule 17) to the SAME original
    text, independently gated, exactly as the frontend does (neither
    recovery's own "already has a newline" check should see the other
    recovery's output -- see QuestionText.jsx's comment on why that
    matters for a step sequence nested inside a List-I entry).
    """
    if "\n" in text:
        return text

    result = text
    if MATCH_RE.search(text):
        result = _insert_breaks_before(result, _MATCH_LABEL_LOOKAHEAD_RE)

    step_labels = _STEP_LABEL_FINDALL_RE.findall(text)
    if len(step_labels) >= 3 and step_labels[0].lower() == "i":
        result = _insert_breaks_before(result, _STEP_LABEL_LOOKAHEAD_RE)

    return result


def simulate_match_table(text: str):
    recovered = recover_flattened_line_breaks(text)
    lines = [l.strip() for l in recovered.split("\n") if l.strip()]
    header, left, right, footer = [], [], [], []
    phase = "header"
    for line in lines:
        if MATCH_RE.search(line) and phase == "header":
            header.append(line)
            continue
        if ALPHA_LIST_RE.match(line):
            phase = "left"
            left.append(line)
            continue
        if NUMBER_COL_RE.match(line):
            phase = "right"
            right.append(line)
            continue
        # A line that doesn't start a NEW labelled item is a continuation
        # of the item currently being built -- e.g. a roman-numeral
        # sub-step line inside a List-I entry's own multi-step content
        # (rule 17). Appended to that item's own text rather than
        # dropped into the footer, mirroring MatchTable's fix in
        # QuestionText.jsx.
        if phase == "left" and left:
            left[-1] = left[-1] + "\n" + line
            continue
        if phase == "right" and right:
            right[-1] = right[-1] + "\n" + line
            continue
        (header if phase == "header" else footer).append(line)
    return {
        "recovered": recovered,
        "lines": len(lines),
        "header": header,
        "left": left,
        "right": right,
        "footer": footer,
    }


async def _run():
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(select(Question).where(Question.status == "draft"))
        ).scalars().all()

        candidates = [
            q for q in rows
            if q.tags and "source:paper_ocr" in q.tags
            and q.text and (
                MATCH_RE.search(q.text)
                or len(_STEP_LABEL_FINDALL_RE.findall(q.text)) >= 3
            )
        ]

        if not candidates:
            print("No draft paper_ocr questions matching List-I/List-II, "
                  "'match the following' phrasing, or a flattened "
                  "sequential sub-step list found at all.")
            return

        for q in candidates:
            print("=" * 78)
            print(f"Question #{q.id}  order_index={q.order_index}  "
                  f"paper_source_id={q.paper_source_id}  category={q.category!r}")
            had_newline = "\n" in q.text
            print(f"had newline in DB text already: {had_newline}")
            print("-" * 78)
            sim = simulate_match_table(q.text)
            if not had_newline:
                print("Recovered text (what the frontend will now split on):")
                print(f"  {sim['recovered']}")
                print("-" * 78)
            print(f"MatchTable simulation -> {sim['lines']} non-empty line(s) total")
            print(f"  header ({len(sim['header'])}): {sim['header']}")
            print(f"  left/Column A ({len(sim['left'])}): {sim['left']}")
            print(f"  right/Column B ({len(sim['right'])}): {sim['right']}")
            print(f"  footer ({len(sim['footer'])}): {sim['footer']}")
            if not sim["left"] and not sim["right"]:
                print("  ⚠ MatchTable would render NOTHING but the header text -- "
                      "no line matched the alpha/number label patterns.")
            print()


def main() -> int:
    if sys.platform == "win32":
        return asyncio.run(
            _run(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
        ) or 0
    return asyncio.run(_run()) or 0


if __name__ == "__main__":
    raise SystemExit(main())
