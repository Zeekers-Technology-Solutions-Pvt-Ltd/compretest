"""Turns a fetched paper's extracted text into LLM-ready chunks
(app/models/paper_source.py -- ExamPaperSource, status="fetched").

This is the middle step of the paper-ingestion pipeline: app/services/
paper_ingestion.py gets a paper from a URL to raw extracted text on disk
(status "fetched"); turning that text into structured draft Questions is
split into steps of its own:

    1. load + chunk the extracted text (this file)
    2. send each chunk to Gemini for structured extraction
       (app/services/paper_extraction.py)
    3. persist the result as draft Questions/AIQuestionBatch
       (app/services/paper_persistence.py)

Deliberately narrow for this slice:
    - No PDF downloading -- that's fetch_pdf() in paper_ingestion.py, and
      this module only ever reads paper.extracted_text_path, which is
      only ever set once that step has already run.
    - No OCR -- scanned/low-text pages were already flagged (not fixed)
      by extract_pdf_text(); this module chunks whatever text exists as-is.
    - No web search / no LLM call -- chunk_text()/parse_paper() only
      produce ParsedChunk objects; nothing here talks to Gemini. That's
      the follow-up slice referenced in ExamPaperSource's docstring
      ("parsing" status -> Gemini structured extraction).
    - No new API route -- app/routers/paper_ingestion.py is untouched;
      a POST /admin/papers/{id}/parse route that calls parse_paper() is
      a separate change.
"""
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.paper_source import ExamPaperSource

logger = logging.getLogger(__name__)

# Roughly how many questions we want to land in a single LLM call's
# worth of text. Kept as a range (not a fixed count) because chunk
# boundaries are only ever placed at a detected question-start, never
# mid-question -- see _split_into_question_blocks()/chunk_text() below --
# so the exact count per chunk is "as close to this as possible without
# cutting a question in half", not an exact quota.
MIN_QUESTIONS_PER_CHUNK = 5
MAX_QUESTIONS_PER_CHUNK = 10

# Matches the "--- Page N ---" markers _extract_pdf_text_sync() in
# app/services/paper_ingestion.py writes into the saved text between
# every page's content. Used to recover which page(s) a chunk's text
# came from -- see _split_into_question_blocks().
_PAGE_MARKER_RE = re.compile(r"---\s*Page\s+(\d+)\s*---")

# Heuristic "a new question starts here" markers, checked at the start of
# a line. Two branches:
#   1. A literal "Q"/"Question" prefix, where the number may be followed
#      by punctuation+space ("Q1. ", "Question 1. ") OR just whitespace/
#      end-of-line with no punctuation at all ("Q.1\n", "Q.1 ") -- covers
#      "Q.1" (period after the Q, nothing after the digit), which the
#      original punctuation-required pattern missed entirely.
#   2. A bare number, which -- with no "Q" prefix to anchor it -- is only
#      trusted when followed by real punctuation ("1.", "1)", "01."),
#      exactly as before; a bare number followed by only whitespace stays
#      unmatched ("2 apples" must never look like a question start).
#      Additionally refused (see the negative lookahead below) when what
#      follows -- across any amount of whitespace, including a line
#      break -- is an option-letter marker ("(A)"/"B)"/etc.): confirmed
#      against the real fetched JEE Advanced 2025 Paper 1 PDF
#      (EXAM_PAPER_STORAGE_PATH), where a fraction split across lines by
#      PyMuPDF's plain-text extraction (see this project's known
#      fraction-linearization limitation -- a numerator/denominator like
#      "2√2/3" extracted as separate lines "2√2" then "3") leaves a
#      bare leftover denominator such as "3)" immediately before that
#      question's own "(C)" option marker. Without this guard, that
#      "3)" reads as a brand-new question start mid-question, silently
#      fracturing one real question into two ParsedChunks -- not a
#      cosmetic miscount, but a chunk boundary landing inside a question,
#      which risks Gemini extracting a truncated question in one chunk
#      and an orphaned, out-of-context option list as a bogus "question"
#      in the next. A real question is never immediately followed by its
#      own first option with nothing else in between, so this guard costs
#      no genuine question-start recognition.
# Deliberately still conservative for this heuristic-chunking-boundary
# role, not the source of truth for question numbering -- Gemini reads
# the whole chunk regardless (see paper_extraction.py), so a numbering
# style this doesn't recognise degrades chunk-boundary quality, not
# question loss, UNLESS it's the only marker style in the whole document
# (see chunk_text()'s "no markers found at all" fallback).
_QUESTION_START_RE = re.compile(
    r"^\s*(?:"
    r"Q(?:uestion)?\.?\s*\d{1,3}(?:[\.\)]\s+|\s+(?=\S)|\s*(?=\r?\n|$))"
    r"|"
    r"\d{1,3}[\.\)](?!\s*\(?[A-F][\.\)])\s+"
    r")",
    re.IGNORECASE,
)

# "SECTION A", "SECTION A - PHYSICS", "PART II" style headers -- a mixed-
# subject booklet (a full NEET/JEE mock covering multiple subjects in one
# PDF) uses these to mark where one subject's questions end and the next
# begins. Never counted as a question itself, but always forces a chunk
# boundary (see chunk_text()) so a single chunk can never straddle two
# different sections -- without this, a chunk could contain e.g. the last
# 2 physics questions and first 3 chemistry questions with no section
# label anywhere inside that specific chunk's text to tell Gemini which
# is which.
_SECTION_HEADER_RE = re.compile(
    r"^\s*(?:SECTION|PART)\s*[-:]?\s*[A-Z0-9]{1,3}\b",
    re.IGNORECASE,
)


class PaperParserError(RuntimeError):
    """Raised when a paper can't be parsed at all -- not found, wrong
    status (extracted text isn't available yet), or the extracted text
    file is missing/empty/unreadable. Never raised for "this chunked
    oddly" -- chunking is a best-effort heuristic, not a validation
    gate."""


@dataclass
class ParsedChunk:
    """One unit of extracted text sized for a single downstream LLM call.

    Nothing here is persisted yet -- these are handed to the (not yet
    implemented) Gemini-extraction step in memory, one at a time or as a
    full list, same shape either way.
    """

    index: int
    text: str
    # Inclusive page range this chunk's text came from, if the extracted
    # text had "--- Page N ---" markers to recover it from (see
    # extract_pdf_text() in app/services/paper_ingestion.py). None when
    # the source text had no page markers at all (e.g. text saved by some
    # future non-paginated extraction path) rather than guessing.
    start_page: Optional[int] = None
    end_page: Optional[int] = None
    # How many question-start markers (see _QUESTION_START_RE) were
    # detected inside this chunk -- informational only, e.g. for logging/
    # admin display ("chunk 3: ~7 questions, pages 4-5"). Not a guarantee
    # of the actual question count once an LLM parses the text for real.
    approx_question_count: int = 0


@dataclass
class _QuestionBlock:
    """Internal building block: one detected question's worth of text
    (from its own question-start marker up to, but not including, the
    next one), plus which page(s) it spans."""

    text: str
    start_page: Optional[int]
    end_page: Optional[int]
    looks_like_question_start: bool = field(default=True)
    # True for a detected "SECTION A" / "PART II" style header block --
    # see _SECTION_HEADER_RE above. Never counted as a question and
    # always forces the chunk being built to close before this block is
    # appended (see chunk_text()).
    is_section_break: bool = field(default=False)


# How many of a page's leading/trailing non-blank lines are checked for
# repeated boilerplate -- a running header/footer always sits right at a
# page edge, so restricting the search window this way means a phrase
# that's merely common (not literally a repeated header/footer) deep
# inside a question's own body text is never a candidate for stripping.
_BOILERPLATE_EDGE_LINES = 2

# A line (after digit-normalization -- see _normalize_line_for_boilerplate)
# recurring at the edge of at least this fraction of a paper's pages is
# treated as a running header/footer and stripped. Deliberately "most",
# not "all" pages: a cover page or a trailing blank page often differs
# slightly from the rest, and requiring unanimous repetition would miss
# real boilerplate on any paper with such an edge-case page.
_BOILERPLATE_MIN_PAGE_FRACTION = 0.6

_DIGITS_RE = re.compile(r"\d+")


def _normalize_line_for_boilerplate(line: str) -> str:
    """Loosely normalizes one line for repeated-boilerplate comparison --
    collapses whitespace and replaces every run of digits with a single
    placeholder. Page numbers are the main reason a real running footer
    wouldn't otherwise compare equal page to page ("Page 3 of 40" vs
    "Page 4 of 40" -- same footer, different digits), so without this a
    genuine footer would never be recognised as "the same line repeated".
    """
    return _DIGITS_RE.sub("#", re.sub(r"\s+", " ", line.strip())).lower()


def strip_repeated_boilerplate(text: str) -> str:
    """Removes lines that recur at the top/bottom of most pages of this
    paper's extracted text -- exam-board watermarks, "Page X of Y",
    running headers/footers (STEP 3's "remove only irrelevant PDF noise
    such as repeated headers/footers when it is safe to do so").

    Applied inside chunk_text() below, before question-start detection --
    NOT inside app/services/paper_ingestion.py's extraction step, so the
    raw extracted_text_path saved to disk stays a complete, untouched
    record of what PyMuPDF actually pulled out of the PDF (the audit
    trail this project already values -- see ExamPaperSource's own
    docstring); only the copy that feeds chunking/Gemini is cleaned.

    Detection is position-restricted (only a page's first/last
    _BOILERPLATE_EDGE_LINES non-blank lines are ever candidates) and
    frequency-gated (_BOILERPLATE_MIN_PAGE_FRACTION), then applied by
    removing any line matching a detected boilerplate pattern anywhere in
    the text -- a real question's own wording recurring verbatim across
    most of a paper's pages is essentially impossible, so this second
    step doesn't need the same position restriction to stay safe.

    A no-op (returns `text` unchanged) for anything under 3 pages, since
    "repeats across most pages" isn't a meaningful signal yet at that
    size -- a single coincidental repeat on a 2-page paper shouldn't risk
    stripping a real line.
    """
    page_positions = [(m.start(), m.end()) for m in _PAGE_MARKER_RE.finditer(text)]
    if len(page_positions) < 3:
        return text

    page_slices = []
    for i, (_, end) in enumerate(page_positions):
        next_start = page_positions[i + 1][0] if i + 1 < len(page_positions) else len(text)
        page_slices.append(text[end:next_start])

    from collections import Counter
    edge_line_counts: Counter = Counter()
    for page_text in page_slices:
        lines = [l for l in page_text.split("\n") if l.strip()]
        edge_lines = lines[:_BOILERPLATE_EDGE_LINES] + lines[-_BOILERPLATE_EDGE_LINES:]
        seen_this_page = set()
        for line in edge_lines:
            norm = _normalize_line_for_boilerplate(line)
            if norm and norm not in seen_this_page:
                edge_line_counts[norm] += 1
                seen_this_page.add(norm)

    threshold = max(2, round(len(page_slices) * _BOILERPLATE_MIN_PAGE_FRACTION))
    boilerplate_norms = {norm for norm, count in edge_line_counts.items() if count >= threshold}
    if not boilerplate_norms:
        return text

    out_lines = []
    stripped_count = 0
    for line in text.split("\n"):
        if _PAGE_MARKER_RE.match(line.strip()):
            out_lines.append(line)
            continue
        if _normalize_line_for_boilerplate(line) in boilerplate_norms:
            stripped_count += 1
            continue
        out_lines.append(line)

    if stripped_count:
        logger.info(
            "Stripped %d repeated header/footer line(s) (%d distinct pattern(s)) before chunking",
            stripped_count, len(boilerplate_norms),
        )
    return "\n".join(out_lines)


def _split_into_question_blocks(text: str) -> List[_QuestionBlock]:
    """Splits raw extracted text (with "--- Page N ---" markers still in
    it) into blocks, each starting at a detected question-number marker
    or a detected section-header line (see _SECTION_HEADER_RE).

    Any text before the first detected question start (headers, exam
    instructions, page markers before question 1, etc.) becomes its own
    leading block with looks_like_question_start=False, so callers can
    choose to fold it into the first real chunk instead of discarding it
    -- exam instructions often matter for downstream parsing (e.g.
    negative marking notes) even though they aren't a question themselves.

    Page tracking: walks the text once, keeping a running "current page"
    that updates whenever a "--- Page N ---" marker is crossed, and
    records the page the block *started* on and the page it *ended* on
    (its last-seen page marker before the next block begins) -- so a
    question whose text happens to span two pages reports both.
    """
    # Find every page-marker and question-start/section-header position in
    # one pass so we can interleave them by position without re-scanning
    # the string per marker type.
    page_positions = [
        (m.start(), int(m.group(1))) for m in _PAGE_MARKER_RE.finditer(text)
    ]
    line_starts = [0] + [m.end() for m in re.finditer(r"\n", text)]
    question_starts = set()
    section_starts = set()
    for pos in line_starts:
        if pos >= len(text):
            continue
        if _QUESTION_START_RE.match(text[pos:]):
            question_starts.add(pos)
        elif _SECTION_HEADER_RE.match(text[pos:]):
            section_starts.add(pos)
    all_starts = sorted(question_starts | section_starts)

    def page_at(pos: int) -> Optional[int]:
        """Page number in effect at character offset `pos` -- the page
        of the last "--- Page N ---" marker at or before pos, or None if
        pos comes before any marker (no page info available yet)."""
        current: Optional[int] = None
        for marker_pos, page_no in page_positions:
            if marker_pos > pos:
                break
            current = page_no
        return current

    if not all_starts:
        # No detected question/section markers anywhere -- e.g. a paper
        # whose numbering style this heuristic doesn't recognise, or
        # genuinely unstructured text. Treat the whole thing as a single
        # block so chunk_text() still produces at least one chunk rather
        # than silently returning nothing.
        if not text.strip():
            return []
        return [
            _QuestionBlock(
                text=text,
                start_page=page_at(0),
                end_page=page_at(len(text) - 1),
                looks_like_question_start=False,
            )
        ]

    blocks: List[_QuestionBlock] = []

    # Leading text before the first detected marker (instructions, cover
    # page, etc.) -- kept, not discarded, see docstring above.
    if all_starts[0] > 0:
        lead_text = text[: all_starts[0]]
        if lead_text.strip():
            blocks.append(
                _QuestionBlock(
                    text=lead_text,
                    start_page=page_at(0),
                    end_page=page_at(all_starts[0] - 1),
                    looks_like_question_start=False,
                )
            )

    for i, start in enumerate(all_starts):
        end = all_starts[i + 1] if i + 1 < len(all_starts) else len(text)
        block_text = text[start:end]
        if not block_text.strip():
            continue
        blocks.append(
            _QuestionBlock(
                text=block_text,
                start_page=page_at(start),
                end_page=page_at(end - 1),
                looks_like_question_start=start in question_starts,
                is_section_break=start in section_starts,
            )
        )

    return blocks


def chunk_text(text: str) -> List[ParsedChunk]:
    """Splits one paper's full extracted text into ParsedChunks of
    roughly MIN_QUESTIONS_PER_CHUNK-MAX_QUESTIONS_PER_CHUNK questions
    each, never cutting a detected question in half.

    Strategy: detect question-start boundaries first (_split_into_
    question_blocks), then greedily pack consecutive whole blocks into a
    chunk until adding the next one would push the chunk over
    MAX_QUESTIONS_PER_CHUNK -- at which point the current chunk is closed
    and a new one starts. A chunk is allowed to go under
    MIN_QUESTIONS_PER_CHUNK only when it's the last one (there simply
    aren't enough remaining questions left to fill it) or the paper has
    fewer than MIN_QUESTIONS_PER_CHUNK questions in total.

    Non-question leading text (instructions/header, if any -- see
    _split_into_question_blocks) is prepended to the first chunk rather
    than dropped or made into a chunk of its own, since a lone
    instructions-only chunk sent to an LLM later would just waste a call.

    Before splitting, repeated header/footer boilerplate is stripped (see
    strip_repeated_boilerplate) and a detected section header ("SECTION A
    - PHYSICS") always forces the current chunk to close before that
    section's first question is added, so a chunk can never straddle two
    sections of a mixed-subject paper.

    Returns [] for empty/whitespace-only input.
    """
    if not text or not text.strip():
        return []

    text = strip_repeated_boilerplate(text)
    blocks = _split_into_question_blocks(text)
    if not blocks:
        return []

    chunks: List[ParsedChunk] = []
    # Parallel to `chunks` -- which section (0-indexed, incremented every
    # time a section-break block is crossed) each chunk was built from.
    # Used only by the trailing-merge step below to refuse merging two
    # chunks that came from different sections; never exposed on
    # ParsedChunk itself since nothing downstream (paper_extraction.py,
    # paper_persistence.py) needs it once chunking is done.
    chunk_sections: List[int] = []
    current_texts: List[str] = []
    current_question_count = 0
    current_start_page: Optional[int] = None
    current_end_page: Optional[int] = None
    current_section = 0

    def flush():
        nonlocal current_texts, current_question_count, current_start_page, current_end_page
        if not current_texts:
            return
        chunks.append(
            ParsedChunk(
                index=len(chunks),
                text="".join(current_texts).strip("\n"),
                start_page=current_start_page,
                end_page=current_end_page,
                approx_question_count=current_question_count,
            )
        )
        chunk_sections.append(current_section)
        current_texts = []
        current_question_count = 0
        current_start_page = None
        current_end_page = None

    for block in blocks:
        is_question = block.looks_like_question_start
        would_exceed_max = is_question and (current_question_count + 1) > MAX_QUESTIONS_PER_CHUNK

        # A section break always closes the current chunk (when there's
        # anything to close) -- unlike would_exceed_max, this fires
        # regardless of how few questions are in the chunk so far, since
        # the goal here is never mixing two sections' questions in one
        # chunk, not hitting a target size.
        if (would_exceed_max or block.is_section_break) and current_texts:
            flush()

        if block.is_section_break:
            # A new section starts here -- bump current_section so the
            # chunk(s) built from here on are recorded as belonging to a
            # different section than whatever came before, which is what
            # lets the trailing-merge step below refuse to stitch this
            # section back onto the previous one.
            current_section += 1
            # The section-header text itself is prepended to the *next*
            # chunk (not discarded) so Gemini still sees which section
            # it's starting, same rationale as keeping leading
            # instructions text -- but it never counts toward that
            # chunk's question quota.
            current_texts.append(block.text)
            if current_start_page is None:
                current_start_page = block.start_page
            if block.end_page is not None:
                current_end_page = block.end_page
            continue

        current_texts.append(block.text)
        if is_question:
            current_question_count += 1
        if current_start_page is None:
            current_start_page = block.start_page
        if block.end_page is not None:
            current_end_page = block.end_page

    flush()

    # Fold a too-small trailing chunk into the previous one when doing so
    # wouldn't blow MAX_QUESTIONS_PER_CHUNK -- avoids e.g. a lone
    # 1-question final chunk when a slightly larger previous chunk had
    # room, without ever exceeding the max. Only merges the very last
    # chunk backward (single pass) since that's the only place greedy
    # packing can leave an avoidably-small remainder.
    #
    # Guarded by chunk_sections: never merges across a section boundary --
    # without this check, a paper whose last section only has a couple of
    # questions (e.g. "SECTION B - CHEMISTRY" with 3 questions, under
    # MIN_QUESTIONS_PER_CHUNK) would silently get re-merged back onto the
    # previous section's chunk, defeating the entire point of
    # _SECTION_HEADER_RE forcing them apart in the first place.
    if (
        len(chunks) >= 2
        and chunk_sections[-1] == chunk_sections[-2]
    ):
        last = chunks[-1]
        prev = chunks[-2]
        if (
            last.approx_question_count
            and last.approx_question_count < MIN_QUESTIONS_PER_CHUNK
            and prev.approx_question_count + last.approx_question_count <= MAX_QUESTIONS_PER_CHUNK
        ):
            merged_text = (prev.text + "\n" + last.text).strip("\n")
            merged = ParsedChunk(
                index=prev.index,
                text=merged_text,
                start_page=prev.start_page,
                end_page=last.end_page if last.end_page is not None else prev.end_page,
                approx_question_count=prev.approx_question_count + last.approx_question_count,
            )
            chunks = chunks[:-2] + [merged]

    # Re-index in case the merge above reduced the count.
    for i, c in enumerate(chunks):
        c.index = i

    return chunks


def _read_extracted_text(paper: ExamPaperSource) -> str:
    if not paper.extracted_text_path:
        raise PaperParserError(
            f"Paper {paper.id} has no extracted_text_path -- it must be fetched "
            "(POST /admin/papers/{id}/fetch) before it can be parsed"
        )
    try:
        with open(paper.extracted_text_path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        raise PaperParserError(
            f"Could not read extracted text for paper {paper.id} at "
            f"'{paper.extracted_text_path}': {exc}"
        ) from exc

    if not text.strip():
        raise PaperParserError(
            f"Extracted text for paper {paper.id} is empty -- nothing to parse"
        )
    return text


async def _load_paper(db: AsyncSession, exam_paper_id: int) -> ExamPaperSource:
    paper = await db.get(ExamPaperSource, exam_paper_id)
    if paper is None:
        raise PaperParserError(f"ExamPaperSource {exam_paper_id} not found")
    return paper


async def get_paper_chunks(db: AsyncSession, exam_paper_id: int) -> List[ParsedChunk]:
    """Loads `exam_paper_id`, reads its extracted text, and returns the
    ParsedChunks for it -- the read-only half of parse_paper() (see
    below), split out so a caller that already has a session/paper (e.g.
    a future POST /admin/papers/{id}/parse route, which will already have
    loaded+authorized the paper via _get_owned_paper_or_404) doesn't need
    to open a second session just to get chunks.

    Raises PaperParserError if the paper doesn't exist, hasn't been
    fetched yet (no extracted_text_path), or its extracted text file is
    missing/unreadable/empty.
    """
    paper = await _load_paper(db, exam_paper_id)
    text = _read_extracted_text(paper)
    chunks = chunk_text(text)
    logger.info(
        "Paper %s: chunked extracted text into %d chunk(s) (~%d total questions detected)",
        exam_paper_id,
        len(chunks),
        sum(c.approx_question_count for c in chunks),
    )
    return chunks


async def parse_paper(exam_paper_id: int) -> List[ParsedChunk]:
    """Entry point for this slice: loads the ExamPaperSource, reads its
    already-extracted PDF text (app/services/paper_ingestion.py must have
    already run -- see PaperParserError below if not), and returns it
    chunked into LLM-sized pieces.

    Opens its own session (AsyncSessionLocal, same convention as the
    background tasks in app/main.py -- _expiry_reaper/_reminder_dispatcher
    -- since this is meant to be callable standalone, e.g. from a
    route/background task/script) rather than requiring a caller-supplied
    session. Read-only: never mutates or commits anything against `paper`.

    NOT done by this function (this is the read-only chunking step only):
        - sending each ParsedChunk to Gemini for structured extraction --
          see app/services/paper_extraction.py::extract_questions_from_chunk
        - creating the AIQuestionBatch(source="paper_ocr") + draft
          Question rows -- see app/services/paper_persistence.py::
          persist_parsed_paper, which calls get_paper_chunks() (not this
          standalone wrapper) internally
        - advancing paper.status past "fetched" -- persist_parsed_paper
          does that once questions actually exist (see the "parsing" /
          "parsed" states documented on ExamPaperSource)

    Raises PaperParserError for anything that stops parsing before it can
    even start (paper not found, not yet fetched, unreadable/empty
    extracted text).
    """
    async with AsyncSessionLocal() as db:
        return await get_paper_chunks(db, exam_paper_id)
