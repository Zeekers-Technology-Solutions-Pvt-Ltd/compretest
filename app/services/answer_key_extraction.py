"""LLM structured-extraction step for a previous-year paper's OWN
trailing answer-key section (as opposed to app/services/
answer_key_matching.py, which only ever applies an already-structured
list of AnswerKeyEntry objects -- hand-typed by an admin today).

Many previous-year papers (the fetched JEE Advanced/Main PDFs in
particular) print the official answer key on the paper's own last
page(s), after the last question -- rather than as a separate document.
This module finds that section in the paper's already-saved extracted
text (app/services/paper_ingestion.py), asks Gemini to transcribe it
into (subject, question_number, answer) rows via the strict schema in
app/schemas/answer_key_extraction.py, converts each row into an
AnswerKeyEntry, and hands the whole list to the EXISTING deterministic
matcher (app/services/answer_key_matching.py::apply_answer_key_to_paper)
-- this module never decides which option is correct itself, it only
transcribes what the key's own text already says, exactly like
app/services/paper_extraction.py transcribes questions rather than
solving them.

Explicitly OUT of scope for this slice:
    - No separate answer_key_pdf_path handling (a distinct answer-key
      PDF fetched via ExamPaperSource.answer_key_url) -- that path isn't
      text-extracted anywhere today; this module only reads
      paper.extracted_text_path, i.e. the SAME PDF's own trailing pages.
      Worth revisiting together if that ever needs the same treatment.
    - No new matching logic -- every rule about what counts as a
      confirmed match (unambiguous, in-range, single entry) still lives
      entirely in answer_key_matching.py; this module is only a text ->
      AnswerKeyEntry[] transcription step in front of it.
"""
import logging
import os
import re
from dataclasses import dataclass
from typing import List, Tuple

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exam import Exam, ExamSubject
from app.models.paper_source import ExamPaperSource
from app.schemas.answer_key_extraction import ExtractedAnswerKeyResponse
from app.services.answer_key_matching import AnswerKeyEntry, apply_answer_key_to_paper

logger = logging.getLogger(__name__)

# Same env var / default / model as app/services/paper_extraction.py --
# one Gemini model for the whole app, not a second config knob.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Matches the "--- Page N ---" markers app/services/paper_ingestion.py's
# _extract_pdf_text_sync() writes between every page's content --
# deliberately its own copy rather than importing that module's private
# _EXTRACTED_PAGE_MARKER_RE, same "each module owns its copy of this
# regex" convention app/services/paper_parser.py already follows for the
# same pattern.
_PAGE_MARKER_RE = re.compile(r"---\s*Page\s+(\d+)\s*---")

# Heading text that marks the start of an official answer key section --
# checked case-insensitively, anywhere in the text (not just at a line
# start, since some PDFs run it into the same line as other content).
# The LAST match is used (see _locate_answer_key_section) -- a paper's
# own table of contents / instructions page mentioning "answer key" once
# near the front is far less likely than the actual key section itself,
# which is what a from-the-end search finds.
_ANSWER_KEY_HEADING_RE = re.compile(r"answer\s*key", re.IGNORECASE)

# Fallback when no heading is found at all -- how many trailing pages of
# the paper's own text to hand to Gemini as "this might be the answer
# key section". A single page is often too little for a 75-100 question
# paper's key (they're normally printed compactly across 1-3 pages), so
# this is deliberately more than one.
DEFAULT_TAIL_PAGE_COUNT = 4


class AnswerKeyExtractionError(RuntimeError):
    """Raised for total failure to even attempt extraction -- paper not
    found/not fetched, missing package/API key, network error, or a
    response that couldn't be parsed/validated at all. Never raised just
    because the model reports key_found=False or returns zero entries --
    that's a normal, valid outcome (this paper's key genuinely isn't in
    its own trailing pages) surfaced back to the caller instead."""


def _page_positions(text: str) -> List[Tuple[int, int]]:
    """[(char_offset, page_no), ...] for every "--- Page N ---" marker in
    `text`, in document order."""
    return [(m.start(), int(m.group(1))) for m in _PAGE_MARKER_RE.finditer(text)]


def _tail_pages_text(text: str, page_count: int) -> Tuple[str, List[int]]:
    """The text of the last `page_count` pages (by "--- Page N ---"
    markers), plus which page numbers those were. Falls back to the
    whole text (page list empty -- "unknown") when the saved text has no
    page markers at all, same "don't guess, just say unknown" convention
    as app/services/paper_ingestion.py::page_infos_from_extracted_text.
    """
    positions = _page_positions(text)
    if not positions:
        return text, []
    start_idx = max(0, len(positions) - page_count)
    start_offset = positions[start_idx][0]
    page_numbers = [page_no for _, page_no in positions[start_idx:]]
    return text[start_offset:], page_numbers


def _locate_answer_key_section(
    text: str, *, tail_page_count: int
) -> Tuple[str, List[int], str]:
    """Finds the best guess at where this paper's own answer-key section
    is, returning (section_text, page_numbers_spanned, method).

    Two strategies, in order:
      1. From the LAST occurrence of an "answer key" heading anywhere in
         the text, to the end of the document -- the strongest signal
         when the source PDF actually labels the section (confirmed
         against real fetched JEE papers, which do).
      2. Failing that, just the last `tail_page_count` pages of the
         paper's own text (DEFAULT_TAIL_PAGE_COUNT by default) -- many
         answer-key tables have no "Answer Key" heading at all, just a
         compact list of numbers/letters after the last question, so
         this is the safety net rather than giving up.

    `method` is "heading" or "tail_pages" -- purely informational, for
    logging/the caller's diagnostics, never itself a correctness signal.
    """
    matches = list(_ANSWER_KEY_HEADING_RE.finditer(text))
    if matches:
        start = matches[-1].start()
        positions = _page_positions(text)
        pages = [page_no for offset, page_no in positions if offset >= start]
        # A heading with no page markers after it (edge case: text saved
        # without markers) still returns the section text itself; pages
        # just comes back empty rather than guessed.
        return text[start:], pages, "heading"

    section_text, pages = _tail_pages_text(text, tail_page_count)
    return section_text, pages, "tail_pages"


async def _resolve_allowed_subjects(db: AsyncSession, paper: ExamPaperSource) -> List[str]:
    """Same rule as app/services/paper_persistence.py::
    _resolve_allowed_subjects (deliberately not imported -- that name is
    private to that module): the closed subject list this paper's
    questions were classified against, so the answer-key prompt uses the
    exact same subject vocabulary Question.category already carries,
    letting a transcribed "PHYSICS" section header line up with the
    matcher's (subject, question_number) keys instead of silently never
    matching due to a wording mismatch.
    """
    if paper.exam_subject_id is not None:
        subject = await db.get(ExamSubject, paper.exam_subject_id)
        return [subject.name] if subject else []
    result = await db.execute(
        select(ExamSubject.name).where(ExamSubject.exam_id == paper.exam_id)
    )
    return [name for (name,) in result.all()]


def _build_answer_key_prompt(section_text: str, *, exam_name: str, allowed_subjects: List[str]) -> str:
    subjects_list = ", ".join(allowed_subjects) if allowed_subjects else "(none supplied)"
    return f"""
You are transcribing an OFFICIAL ANSWER KEY table from a real exam
paper's own trailing page(s). You are NOT solving anything -- every
answer below was already printed in the source; your only job is to
read it correctly and put it into structured rows.

Exam: {exam_name}

Source text (the tail of the paper, which may or may not actually
contain an answer key -- see "key_found" below):
---
{section_text}
---

Known subjects for this paper (if the key groups entries under a
subject heading, use ONLY these exact labels for "subject" when a
heading matches one of them; otherwise leave "subject" null for that
entry -- never invent a subject label that doesn't appear here):
{subjects_list}

STRICT RULES:
1. If the text above does NOT actually contain a real answer-key table
   (e.g. it's just more questions, instructions, or blank/irrelevant
   content), return an empty "entries" list and set "key_found" to
   false. Do not force entries out of text that isn't really a key.
2. Many papers restart question numbering at 1 for each subject/section
   (e.g. Mathematics 1-30, Physics 1-30, Chemistry 1-30 all in one key).
   Track which subject heading you are currently under (Mathematics/
   Physics/Chemistry or similar -- match it to the known subjects list
   above) and set "subject" on every entry accordingly. If the key is
   for a single-subject paper with no subject headings at all, leave
   "subject" null on every entry.
3. Transcribe "answer" EXACTLY as printed for that question -- a single
   option letter ("A", "B", "C", "D"), multiple letters if the key shows
   more than one ("A, C" or "AC"), a plain number for a numerical-value
   question ("105"), or a range ("1.15 to 1.25") -- whatever the source
   actually shows, verbatim. Do NOT normalize, reformat, solve, or
   collapse a multi-letter/range answer down to a single letter.
4. Do NOT invent an entry for a question number that isn't actually
   listed in the key text. Do NOT skip a question number that IS listed,
   even if its answer looks unusual (blank/dropped/"BONUS" -- transcribe
   whatever is actually printed as the "answer" string, even if it's not
   a clean single letter; rule 3 already says never to normalize it).
5. Never repeat the same (subject, question_number) with two different
   answers unless the source text itself genuinely prints it twice --
   transcribe what's there, don't deduplicate or invent.
6. Return only the JSON object described by the response schema -- no
   markdown fences, no commentary, no extra fields.
"""


def _call_gemini_sync(prompt: str) -> ExtractedAnswerKeyResponse:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "Answer-key extraction requires the 'google-genai' package -- "
            "run `pip install google-genai` (or add it to requirements.txt "
            "and reinstall) and restart the server"
        ) from exc

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set on the server")

    client = genai.Client(api_key=api_key, http_options={"timeout": 120000})

    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ExtractedAnswerKeyResponse,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:
        logger.exception("Gemini answer-key extraction call failed")
        raise RuntimeError(f"AI answer-key extraction request failed: {exc}") from exc

    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        if isinstance(parsed, ExtractedAnswerKeyResponse):
            return parsed
        return ExtractedAnswerKeyResponse.model_validate(parsed)

    # Fallback for SDK/model combinations that don't honor response_schema
    # -- same strip-fences-then-parse approach as
    # app/services/paper_extraction.py::_call_gemini_sync.
    import json
    raw_text = (getattr(response, "text", None) or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text, flags=re.MULTILINE)
    cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE).strip()
    if not cleaned:
        raise RuntimeError("Gemini returned an empty response")
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Gemini did not return valid JSON: {exc}") from exc
    return ExtractedAnswerKeyResponse.model_validate(data)


@dataclass
class AnswerKeyExtractionResult:
    """What auto_extract_and_apply_answer_key() below returns -- the
    transcription's own diagnostics (key_found, entries_extracted, which
    method located the section, which pages it came from) PLUS the
    downstream matcher's summary (matched/unmatched/total), so a caller
    can tell "we found no key at all" apart from "we found a key but it
    didn't match this paper's questions" apart from "it matched fine".
    """
    key_found: bool
    entries_extracted: int
    located_via: str
    pages_used: List[int]
    matched: int
    unmatched: int
    total: int


async def extract_answer_key_entries(
    section_text: str, *, exam_name: str, allowed_subjects: List[str]
) -> ExtractedAnswerKeyResponse:
    """Runs one Gemini call over `section_text` and returns the validated
    ExtractedAnswerKeyResponse. Raises AnswerKeyExtractionError for total
    failure (missing package/key, network error, unparseable response) --
    never for "the model found no key", which is key_found=False with an
    empty entries list, not an error.
    """
    if not section_text or not section_text.strip():
        raise AnswerKeyExtractionError("Nothing to extract from -- section text is empty")

    prompt = _build_answer_key_prompt(section_text, exam_name=exam_name, allowed_subjects=allowed_subjects)
    try:
        return await run_in_threadpool(_call_gemini_sync, prompt)
    except RuntimeError as exc:
        raise AnswerKeyExtractionError(str(exc)) from exc
    except Exception as exc:
        raise AnswerKeyExtractionError(f"Could not parse answer-key extraction response: {exc}") from exc


async def auto_extract_and_apply_answer_key(
    db: AsyncSession,
    paper_id: int,
    *,
    tail_page_count: int = DEFAULT_TAIL_PAGE_COUNT,
) -> AnswerKeyExtractionResult:
    """End-to-end: locate this paper's own trailing answer-key section in
    its already-extracted text, transcribe it via Gemini, and apply it to
    this paper's draft questions via the EXISTING deterministic matcher
    (app/services/answer_key_matching.py::apply_answer_key_to_paper) --
    exactly as if an admin had hand-typed the same entries into
    POST /admin/papers/{paper_id}/answer-key.

    Commit-free, same contract as apply_answer_key_to_paper /
    persist_parsed_paper -- the caller (the route) commits.

    Raises AnswerKeyExtractionError if the paper doesn't exist, hasn't
    been fetched yet (no extracted_text_path), or the Gemini call fails
    outright. Returns normally (key_found=False, zero counts) when no
    answer-key section could be found/transcribed -- that's a valid
    "nothing to apply" outcome, not a failure.
    """
    paper = await db.get(ExamPaperSource, paper_id)
    if paper is None:
        raise AnswerKeyExtractionError(f"ExamPaperSource {paper_id} not found")
    if not paper.extracted_text_path:
        raise AnswerKeyExtractionError(
            f"Paper {paper_id} has no extracted text yet -- fetch it first "
            "(POST /admin/papers/{id}/fetch)"
        )

    exam = await db.get(Exam, paper.exam_id)
    exam_name = exam.name if exam else f"Exam {paper.exam_id}"

    try:
        with open(paper.extracted_text_path, "r", encoding="utf-8") as fh:
            full_text = fh.read()
    except OSError as exc:
        raise AnswerKeyExtractionError(
            f"Could not read extracted text for paper {paper_id}: {exc}"
        ) from exc

    section_text, pages_used, located_via = _locate_answer_key_section(
        full_text, tail_page_count=tail_page_count
    )
    allowed_subjects = await _resolve_allowed_subjects(db, paper)

    response = await extract_answer_key_entries(
        section_text, exam_name=exam_name, allowed_subjects=allowed_subjects
    )

    if not response.key_found or not response.entries:
        logger.info(
            "Paper %s: no answer key found in its own trailing text (located_via=%s, pages=%s)",
            paper_id, located_via, pages_used,
        )
        return AnswerKeyExtractionResult(
            key_found=response.key_found,
            entries_extracted=0,
            located_via=located_via,
            pages_used=pages_used,
            matched=0,
            unmatched=0,
            total=0,
        )

    entries = [
        AnswerKeyEntry(
            question_number=e.question_number,
            option=e.answer,
            subject=e.subject,
        )
        for e in response.entries
    ]
    summary = await apply_answer_key_to_paper(db, paper_id, entries)

    logger.info(
        "Paper %s: auto-extracted %d answer-key entry(ies) (located_via=%s, pages=%s) -- "
        "%d matched, %d unmatched of %d",
        paper_id, len(entries), located_via, pages_used,
        summary["matched"], summary["unmatched"], summary["total"],
    )
    return AnswerKeyExtractionResult(
        key_found=True,
        entries_extracted=len(entries),
        located_via=located_via,
        pages_used=pages_used,
        matched=summary["matched"],
        unmatched=summary["unmatched"],
        total=summary["total"],
    )
