"""Deterministic-layer validation harness for a single real exam PDF.

    python -m scripts.validate_paper_extraction path/to/paper.pdf

Runs ONLY the deterministic half of the ingestion pipeline:

    PDF -> PyMuPDF text extraction (app/services/paper_ingestion.py)
        -> boilerplate stripping + question-boundary detection + chunking
           (app/services/paper_parser.py)

and prints a validation report. Deliberately stops before Gemini: the
point is to find extraction errors while they're still visible, rather
than after an LLM has smoothed over them. Nothing here calls
paper_extraction.py, nothing touches the database, nothing is persisted,
and no network request is made -- it reads one local PDF file and prints.

Read-only against the pipeline modules: this script imports and measures
them, it does not modify or monkeypatch anything. A few underscore-
prefixed internals are imported deliberately (_extract_pdf_text_sync to
skip the async/threadpool wrapper, _split_into_question_blocks and
_QUESTION_START_RE to report on boundary detection itself) -- acceptable
for a dev/validation script that is not part of the app's runtime.

Excerpts are capped at EXCERPT_CHARS per question and only a handful of
representative questions are shown -- enough to eyeball correctness,
without reproducing a copyrighted paper.
"""
import argparse
import os
import re
import sys
import unicodedata
from collections import Counter
from typing import Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.paper_ingestion import (  # noqa: E402
    GARBLED_TEXT_RATIO_THRESHOLD,
    MIN_CHARS_FOR_TEXT_PAGE,
    _extract_pdf_text_sync,
)
from app.services.paper_parser import (  # noqa: E402
    _PAGE_MARKER_RE,
    _QUESTION_START_RE,
    _split_into_question_blocks,
    chunk_text,
    strip_repeated_boilerplate,
)

EXCERPT_CHARS = 320

# Symbols that matter for equation-heavy papers (STEP 5). Presence alone
# doesn't prove correctness -- but a physics/maths paper extracting with
# ZERO of these is a strong signal the math font decoded badly.
MATH_SYMBOLS = "√π∞≤≥≠±×÷∫∑∆θαβγλμΩ°⃗−"
SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ"
SUBSCRIPTS = "₀₁₂₃₄₅₆₇₈₉"

_PUA_RE = re.compile("[\uE000-\uF8FF]")
_OPTION_RE = re.compile(r"^\s*\(?([A-D])[\.\)]\s+", re.MULTILINE)


def _rule(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def _excerpt(text: str, limit: int = EXCERPT_CHARS) -> str:
    collapsed = re.sub(r"\n{3,}", "\n\n", text.strip())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit] + " […truncated]"


def report_pages(pages: List[Dict]) -> None:
    _rule("STEP 4/6 -- PAGE EXTRACTION")
    scanned = [p for p in pages if p["likely_scanned"]]
    garbled = [p for p in pages if p["likely_garbled"]]
    two_col = [p for p in pages if p["layout"] == "two_column"]

    print(f"pages total         : {len(pages)}")
    print(f"two-column detected : {len(two_col)}  {[p['page_no'] for p in two_col][:20]}")
    print(f"likely_scanned      : {len(scanned)}  {[p['page_no'] for p in scanned][:20]}")
    print(f"likely_garbled      : {len(garbled)}  {[p['page_no'] for p in garbled][:20]}")
    print(f"(thresholds: <{MIN_CHARS_FOR_TEXT_PAGE} chars = scanned, "
          f">{GARBLED_TEXT_RATIO_THRESHOLD:.0%} bad glyphs = garbled)")

    print("\nper-page detail (first 30):")
    print(f"  {'page':>4} {'chars':>7} {'garbled':>8}  layout         flags")
    for p in pages[:30]:
        flags = []
        if p["likely_scanned"]:
            flags.append("SCANNED?")
        if p["likely_garbled"]:
            flags.append("GARBLED?")
        print(f"  {p['page_no']:>4} {p['char_count']:>7} {p['garbled_ratio']:>8.4f}  "
              f"{p['layout']:<14} {' '.join(flags)}")


def report_text_quality(text: str) -> None:
    """STEP 6 -- character-level sanity, independent of char count."""
    _rule("STEP 6 -- TEXT QUALITY")
    replacement = text.count("\ufffd")
    pua = len(_PUA_RE.findall(text))
    math_found = {c for c in MATH_SYMBOLS if c in text}
    sup_found = {c for c in SUPERSCRIPTS if c in text}
    sub_found = {c for c in SUBSCRIPTS if c in text}

    print(f"U+FFFD replacement chars : {replacement}")
    print(f"Private-Use-Area chars   : {pua}")
    print(f"math symbols present     : {len(math_found):>2} -> {''.join(sorted(math_found))}")
    print(f"superscripts present     : {len(sup_found):>2} -> {''.join(sorted(sup_found))}")
    print(f"subscripts present       : {len(sub_found):>2} -> {''.join(sorted(sub_found))}")

    if replacement or pua:
        print("\n  ⚠ broken glyphs present -- inspect those pages as images")
    if not math_found and not sup_found and not sub_found:
        print("\n  ⚠ NO math symbols/scripts anywhere. For a JEE/NEET paper this")
        print("    usually means the math font decoded to plain ASCII or was lost.")

    # Rare-character histogram: an embedded-font failure often shows up as
    # a handful of odd codepoints repeated implausibly often.
    odd = Counter(
        c for c in text
        if not c.isalnum() and not c.isspace()
        and c not in ".,;:!?()[]{}<>/\\|-_=+*&^%$#@~`'\"" + MATH_SYMBOLS
    )
    if odd:
        print("\n  most common unusual characters:")
        for ch, count in odd.most_common(12):
            try:
                name = unicodedata.name(ch)
            except ValueError:
                name = "<unnamed>"
            print(f"    U+{ord(ch):04X} {ch!r:>6} x{count:<6} {name}")


def report_boundaries(raw_text: str) -> None:
    _rule("STEP 4 -- QUESTION BOUNDARY DETECTION")
    cleaned = strip_repeated_boilerplate(raw_text)
    stripped_lines = len(raw_text.split("\n")) - len(cleaned.split("\n"))
    print(f"boilerplate lines stripped : {stripped_lines}")

    blocks = _split_into_question_blocks(cleaned)
    questions = [b for b in blocks if b.looks_like_question_start]
    sections = [b for b in blocks if b.is_section_break]
    lead = [b for b in blocks if not b.looks_like_question_start and not b.is_section_break]

    print(f"detected question blocks   : {len(questions)}")
    print(f"detected section headers   : {len(sections)}")
    print(f"non-question lead blocks   : {len(lead)}")

    if not questions:
        print("\n  ⚠ ZERO questions detected -- numbering style is unrecognised.")
        print("    Check the first lines of the PDF against _QUESTION_START_RE.")
        return

    multipage = [b for b in questions
                 if b.start_page is not None and b.end_page is not None
                 and b.end_page > b.start_page]
    print(f"multi-page questions       : {len(multipage)}")
    for b in multipage[:5]:
        first = b.text.strip().split("\n")[0][:60]
        print(f"    pages {b.start_page}->{b.end_page}  {first!r}")

    no_page = [b for b in questions if b.start_page is None]
    if no_page:
        print(f"\n  ⚠ {len(no_page)} question block(s) have no page attribution")


def report_chunks(raw_text: str) -> None:
    _rule("STEP 4 -- CHUNKING")
    chunks = chunk_text(raw_text)
    total_q = sum(c.approx_question_count for c in chunks)
    print(f"chunks produced : {len(chunks)}")
    print(f"~questions total: {total_q}")
    print(f"\n  {'idx':>3} {'~q':>3} {'pages':>10}  {'chars':>7}")
    for c in chunks:
        pages = f"{c.start_page}-{c.end_page}" if c.start_page is not None else "?"
        print(f"  {c.index:>3} {c.approx_question_count:>3} {pages:>10}  {len(c.text):>7}")

    empty = [c for c in chunks if c.approx_question_count == 0]
    if empty:
        print(f"\n  ⚠ {len(empty)} chunk(s) contain no detected question")


def report_sample_questions(raw_text: str, sample: int) -> None:
    """STEP 5/9 -- representative questions only, short excerpts."""
    _rule(f"STEP 5/9 -- SAMPLE QUESTIONS (first {sample}, excerpted)")
    cleaned = strip_repeated_boilerplate(raw_text)
    blocks = [b for b in _split_into_question_blocks(cleaned) if b.looks_like_question_start]

    for b in blocks[:sample]:
        options = _OPTION_RE.findall(b.text)
        body = _PAGE_MARKER_RE.sub("", b.text)
        has_math = any(c in b.text for c in MATH_SYMBOLS + SUPERSCRIPTS + SUBSCRIPTS)
        print(f"\n--- pages {b.start_page}..{b.end_page} | "
              f"options detected: {options or 'NONE'} | "
              f"math symbols: {'yes' if has_math else 'no'}")
        print(_excerpt(body))
        if len(options) < 4:
            print("  ⚠ fewer than 4 option labels found in this block")
        if len(set(options)) != len(options):
            print("  ⚠ duplicate option labels -- possible column-order problem")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", help="path to a local PDF (already downloaded)")
    parser.add_argument("--sample", type=int, default=4,
                        help="how many questions to excerpt (default 4)")
    parser.add_argument("--dump-text", metavar="PATH",
                        help="also write the full raw extracted text here for manual diffing")
    args = parser.parse_args()

    if not os.path.isfile(args.pdf):
        print(f"No such file: {args.pdf}", file=sys.stderr)
        return 2

    print(f"Validating: {args.pdf}")
    try:
        raw_text, pages = _extract_pdf_text_sync(args.pdf)
    except Exception as exc:
        print(f"\nExtraction failed outright: {exc}", file=sys.stderr)
        return 1

    report_pages(pages)
    report_text_quality(raw_text)
    report_boundaries(raw_text)
    report_chunks(raw_text)
    report_sample_questions(raw_text, args.sample)

    if args.dump_text:
        with open(args.dump_text, "w", encoding="utf-8") as fh:
            fh.write(raw_text)
        print(f"\nRaw extracted text written to {args.dump_text}")

    _rule("DONE -- deterministic layer only, Gemini not invoked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
