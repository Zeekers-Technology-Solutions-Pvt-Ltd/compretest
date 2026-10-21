"""Connects the paper parser/extractor (app/services/paper_parser.py,
app/services/paper_extraction.py) to the database: turns one paper's
validated ExtractedQuestion objects into draft Question rows, grouped
under one AIQuestionBatch(source="paper_ocr") -- using the EXISTING
Question/AIQuestionBatch models (app/models/quiz.py) as-is. No new
tables, no new columns.

Conventions this module deliberately reuses rather than reinvents (see
each field's inline comment below for the exact rationale):
    - Question.status = "draft"                 -- never "approved"; see
                                                     "Never auto-publish"
    - Question.category                          -- subject (matches the
                                                     ExamPaperSource docstring:
                                                     "subject assignment for
                                                     now goes through
                                                     Question.category")
    - Question.topic                             -- chapter (free-text,
                                                     same "not FK'd yet"
                                                     convention as
                                                     Question.category/co_code)
    - Question.tags                              -- includes "source:paper_ocr"
                                                     and, when applicable,
                                                     "needs_review" /
                                                     "has_diagram"
    - Question.paper_source_id / generation_batch_id -- provenance, already
                                                     on the model for exactly
                                                     this purpose
    - Question.confidence_score                  -- the extraction's own
                                                     confidence, already a
                                                     Numeric(3,2) column
    - Question.correct_option left None,
      Question.answer_source left at its "manual"
      default                                     -- no answer is ever
                                                     asserted here at all
                                                     (never mind "guessed" --
                                                     see build_question_kwargs)
    - AIQuestionBatch.source = "paper_ocr"        -- the exact convention
                                                     already documented on
                                                     AIQuestionBatch itself
                                                     for this case

Known gap (see module docstring bottom / the caller-facing report): the
project has no Chapter/taxonomy table at all today -- Question.topic is
free text, not FK'd to anything (same as Question.category/co_code). So
"associate the existing chapter" is implemented as "only ever assign a
chapter value that was in the caller-supplied allowed_chapters list" --
there is nothing in the schema yet to look that value up *against*
besides whatever list the caller passes in. allowed_subjects, by
contrast, IS resolved from an existing table (ExamSubject) automatically.
"""
import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional, Set

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import imagekit_client
from app.database import AsyncSessionLocal
from app.models.exam import Exam, ExamSubject
from app.models.paper_source import ExamPaperSource
from app.models.quiz import AIQuestionBatch, Question, now_ist
from app.schemas.paper_extraction import ExtractedQuestion
from app.services.paper_extraction import PaperExtractionError, extract_questions_from_chunk
from app.services.paper_ingestion import page_infos_from_extracted_text
from app.services.paper_page_render import (
    PageRenderError,
    pages_with_embedded_images,
    render_page_region_to_png_bytes,
)
from app.services.paper_parser import PaperParserError, get_paper_chunks

logger = logging.getLogger(__name__)

# Matches the "--- Page N ---" markers app/services/paper_ingestion.py's
# _extract_pdf_text_sync() writes between every page's content --
# deliberately its own copy rather than importing that module's private
# _EXTRACTED_PAGE_MARKER_RE, same "each module owns its copy of this
# regex" convention already followed by app/services/paper_parser.py and
# app/services/answer_key_extraction.py for the same pattern.
_PAGE_MARKER_RE = re.compile(r"---\s*Page\s+(\d+)\s*---")

# "Match List-I with List-II", "Match the following", "Column-I ...
# Column-II" -- the family of two-column matching-question tables this
# platform renders as a List-I/List-II display (see rule 16 in
# app/services/paper_extraction.py's prompt). Deliberately broad/OR'd
# rather than one strict pattern, since real papers phrase the heading
# several different ways.
_MATCHING_TABLE_RE = re.compile(
    r"match\s+(?:the\s+following|list)|"
    r"list\s*-?\s*i\b.{0,120}list\s*-?\s*ii\b|"
    r"column\s*-?\s*i\b.{0,120}column\s*-?\s*ii\b",
    re.IGNORECASE | re.DOTALL,
)


def _pages_with_matching_tables(text: str) -> Set[int]:
    """Page numbers whose text looks like it contains a List-I/List-II
    (or Column-I/Column-II) matching-question table -- see
    _MATCHING_TABLE_RE above.

    Why this matters specifically for the image fallback: a genuine
    bordered table like this has cells that PyMuPDF's plain-text
    extraction does NOT reliably read in strict row order, especially
    when one column's cells span more than one line (e.g. a long
    "Elements which show properties of both metals and non-metal"
    description next to a short "Fr, Ra" element pair) -- the numerals/
    letters can end up paired with the WRONG row's text before the
    extraction step (app/services/paper_extraction.py) ever sees it,
    silently producing a plausible-looking but wrong List-I<->List-II
    (and therefore wrong final A-D answer-combination) mapping. This is
    confirmed against a real fetched paper where every one of a
    transcribed match question's four answer-combination options failed
    to match any of the four options actually printed in the source.

    Unlike the likely_scanned/likely_garbled heuristics in
    app/services/paper_ingestion.py (which catch characters failing to
    decode), this is a CONTENT-based signal -- the characters decoded
    just fine, the table's internal row alignment is what's suspect --
    so it's checked independently and unioned into flagged_pages
    regardless of whether those OCR-quality flags fired for the same
    page. See persist_parsed_paper() below for where this is merged in.
    """
    matches = list(_PAGE_MARKER_RE.finditer(text))
    if not matches:
        return set()

    pages: Set[int] = set()
    for i, match in enumerate(matches):
        body_start = match.end()
        body_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        if _MATCHING_TABLE_RE.search(text[body_start:body_end]):
            pages.add(int(match.group(1)))
    return pages


# Every paper-ingested question is created as this type -- the expected
# extraction schema is always a 4-ish-option MCQ (app/schemas/
# paper_extraction.py::ExtractedOption list), matching QuestionType.
# multiple_choice (app/models/quiz.py). No other question_type is ever
# produced by this pipeline.
QUESTION_TYPE = "multiple_choice"

# A question is only eligible for duplicate-matching-by-number when its
# question_number is a real, positive value -- 0/None means "the parser
# couldn't tell", and two such questions from different runs must never
# be treated as the same question just because they're both "unknown".
_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_for_signature(text: str) -> str:
    """Collapses whitespace and lowercases so two extractions of the same
    question that differ only in incidental whitespace/case (a very live
    possibility given the LLM is re-run, not byte-identical each time)
    still hash to the same signature. Deliberately NOT more aggressive
    than this (no punctuation stripping, no stemming) -- rule 7 says the
    original text is never rewritten, so an actually-different question's
    wording should still produce a different signature.
    """
    return _WHITESPACE_RE.sub(" ", text.strip().lower())


def question_signature(text: str) -> str:
    """Stable content-hash used for duplicate detection -- see
    ExistingQuestionKeys/is_duplicate below."""
    return hashlib.sha256(_normalize_for_signature(text).encode("utf-8")).hexdigest()


@dataclass
class ExistingQuestionKeys:
    """The three independent signals used to decide "have we already
    created this question for this paper": a content-hash of every
    existing Question.text for this paper_source_id, the set of
    already-used (subject, question_number) pairs (question_number is
    stored in Question.order_index, subject in Question.category -- see
    build_question_kwargs) where question_number > 0, and the set of
    already-used (question_number, source_page_start) pairs -- a
    subject-agnostic backstop, see `pages`'s own comment below for why.
    Any one matching is treated as a duplicate -- see is_duplicate().

    Keyed by (subject, question_number), NOT bare question_number: a
    real mixed-subject exam paper (confirmed against an actual JEE
    Advanced 2025 Paper 1 combined Math+Physics+Chemistry PDF) numbers
    each subject's questions independently starting from 1 -- Math has
    its own Q.1-Q.16, Physics has an unrelated Q.1-Q.16, Chemistry has
    another unrelated Q.1-Q.16. A bare-number key would treat Physics's
    Q.1 as a duplicate of Math's Q.1 the moment Math's was persisted,
    silently dropping every subject after the first as "already seen" --
    the correct behaviour is to scope numeric identity to "this number,
    within this subject", exactly as the paper itself does.
    """

    signatures: set = field(default_factory=set)
    numbers: set = field(default_factory=set)
    # (question_number, source_page_start) pairs already seen, WITHOUT
    # subject -- a subject-agnostic backstop for exactly the case where
    # two extraction passes over the same match-table/List-I-List-II
    # question disagree on "subject" (one confidently tags it, e.g.
    # "Physics", the other comes back null because that pass was less
    # sure -- a real, observed failure mode for these tables
    # specifically, since one pass may see the image-fallback render and
    # the other may not). That disagreement makes the (subject, number)
    # key in `numbers` above treat them as two different questions, so
    # both get persisted. Same question number on the SAME page is,
    # unlike bare number matching across a whole paper, not vulnerable to
    # the real mixed-subject-numbering collision `numbers` guards against
    # (see this class's own docstring) -- that collision is between
    # DIFFERENT subjects' sections, which live on different pages, never
    # the same page. So pairing number with page instead of subject is a
    # safe, narrower identity signal for this specific gap. Only
    # populated/checked when both question_number and source_page_start
    # are real values (never 0/None on either side) -- see is_duplicate.
    pages: set = field(default_factory=set)


def is_duplicate(extracted: ExtractedQuestion, existing: ExistingQuestionKeys) -> bool:
    """True if `extracted` matches something already persisted for this
    paper, by either signal:
      - same normalized question text (handles: re-running the parser on
        the same paper, or overlapping chunk boundaries producing the
        same question twice in one run)
      - same (subject, question_number) (handles: the LLM transcribing
        the same question's wording slightly differently between two
        runs, which a pure text-hash would miss -- a paper's own
        question numbering, scoped to its subject, is a stronger
        identity signal than exact transcription).
      - same (question_number, source_page_start), ignoring subject
        (handles: two extraction passes disagreeing on subject for the
        SAME question -- e.g. a match-table question one pass classifies
        as "Physics" and another pass, less confidently, returns with
        subject=null. That disagreement defeats the (subject, number)
        signal above even though it's clearly the same question. Safe to
        ignore subject here specifically because it's paired with page:
        the real mixed-subject-numbering collision this module guards
        against is between different subjects' sections, which occupy
        different pages, never the same one.)
    question_number 0/None is never used for matching (neither is
    source_page_start None/0) -- see _WHITESPACE_RE comment above.
    Subject is included in the `numbers` key (rather than number alone)
    so a mixed-subject paper whose sections all restart numbering at 1
    never has one subject's question mistaken for another's -- see
    ExistingQuestionKeys' docstring for the real paper that exposed this.
    """
    if question_signature(extracted.question_text) in existing.signatures:
        return True
    if extracted.question_number and (extracted.subject, extracted.question_number) in existing.numbers:
        return True
    if (
        extracted.question_number
        and extracted.source_page_start
        and (extracted.question_number, extracted.source_page_start) in existing.pages
    ):
        return True
    return False


def build_question_kwargs(extracted: ExtractedQuestion, *, paper, batch_id: int) -> dict:
    """Pure mapping from one validated ExtractedQuestion to the kwargs for
    Question(**kwargs) -- no DB access, so this is unit-testable with any
    paper-like object that has .id/.owner_id/.organization_id (a real
    ExamPaperSource or a lightweight stand-in).

    Every "never invent/assume" rule from the extraction step is
    preserved here rather than re-decided:
      - correct_option/correct_options are never set (no answer field
        exists on ExtractedQuestion at all -- see
        app/schemas/paper_extraction.py) -- "if the answer is not
        verified by an answer key, leave the official correct answer
        empty/null" is satisfied by construction, not by a conditional.
      - answer_source is left at the Question model's own "manual"
        default -- never set to "llm_guess", since this pipeline never
        captures an LLM-guessed answer to begin with (that value is
        reserved for a *future* slice that actually asks the model to
        work out an answer when no official key exists -- see
        app/models/quiz.py Question.answer_source's own docstring).
      - status is always "draft" -- an admin must explicitly approve
        before a paper-ingested question can ever be published, matching
        every other AI-produced Question in the app.
      - subject/chapter are copied through exactly as the (already
        allowed-list-validated) extraction returned them -- this
        function does not re-validate them; that already happened in
        app/schemas/paper_extraction.py::validate_against_allowed().
    """
    tags: List[str] = ["source:paper_ocr"]
    if extracted.needs_review:
        tags.append("needs_review")
    if extracted.has_diagram:
        tags.append("has_diagram")
    if extracted.verified_with_image:
        # This question's chunk had a page-image fallback attached (see
        # app/services/paper_extraction.py) -- informational provenance
        # for the review screen, same tag-based convention as
        # needs_review/has_diagram above rather than a dedicated column.
        tags.append("image_verified")

    confidence = extracted.confidence_score if extracted.confidence_score is not None else 0.0
    confidence = round(max(0.0, min(1.0, float(confidence))), 2)

    return dict(
        owner_id=paper.owner_id,
        organization_id=paper.organization_id,
        quiz_id=None,  # not linked to any quiz -- only happens on publish, never here
        text=extracted.question_text,  # verbatim -- never rewritten (rule 7)
        options=[opt.text for opt in extracted.options],  # order preserved (rule 8)
        correct_option=None,
        correct_options=[],
        explanation=None,
        question_type=QUESTION_TYPE,
        points=1,
        tags=tags,
        category=extracted.subject,  # existing subject-tagging convention
        topic=extracted.chapter,     # existing chapter-tagging convention (free text)
        difficulty=extracted.difficulty,
        is_active=True,
        status="draft",  # never auto-publish
        generation_batch_id=batch_id,
        paper_source_id=paper.id,
        answer_source="manual",  # no answer asserted -- see docstring above
        confidence_score=confidence,
        # Page(s) of the source PDF this question came from, straight from
        # the extraction step (never re-derived/guessed here) -- lets the
        # review UI open "{paper.source_url}#page=N" directly.
        source_page_start=extracted.source_page_start,
        source_page_end=extracted.source_page_end,
        # Reuses order_index (an existing column, "explicit display/take
        # order" per its own docstring in app/models/quiz.py) to carry the
        # paper's own question number -- there is no dedicated column for
        # this, and order_index is otherwise unused/zero for a draft
        # question with no quiz_id. Doubles as half of the duplicate-
        # detection key (see is_duplicate). 0 when the parser/model
        # couldn't determine a number.
        order_index=extracted.question_number or 0,
    )


async def _attach_diagram_image(db: AsyncSession, question: Question, paper, extracted: ExtractedQuestion) -> None:
    """Crops extracted.diagram_bbox out of the source PDF's
    extracted.diagram_page and uploads it to ImageKit, setting
    question.image_url on success.

    Called only when has_diagram/diagram_bbox/diagram_page/raw_pdf_path
    are all already confirmed present by the caller -- this function's
    only job is the crop + upload + assign, and to make every failure
    mode non-fatal to the paper as a whole (a bad crop or a flaky
    ImageKit upload should never lose the question itself, just its
    image -- same posture as image_pages rendering failures in
    app/services/paper_extraction.py).

    Needs question.id, which doesn't exist until the row is actually
    inserted -- flushes (not commits) the session to assign it without
    ending the caller's transaction, same convention as the batch.id
    flush earlier in persist_parsed_paper().
    """
    try:
        await db.flush()  # assigns question.id
        png_bytes = await run_in_threadpool(
            render_page_region_to_png_bytes, paper.raw_pdf_path, extracted.diagram_page, extracted.diagram_bbox,
        )
        url = await run_in_threadpool(
            imagekit_client.upload_paper_question_diagram, png_bytes, paper.id, question.id,
        )
        question.image_url = url
    except (PageRenderError, RuntimeError) as exc:
        # RuntimeError covers imagekit_client's own upload-failure/
        # not-configured errors (see app/core/imagekit_client.py) --
        # both are treated the same as "no crop available": the
        # question still gets created with has_diagram=true (via its
        # existing tag, set in build_question_kwargs) so a human
        # reviewer still knows to check the source PDF page themselves.
        logger.warning(
            "Paper %s: could not attach diagram image for a question on page %s, "
            "continuing without it: %s", paper.id, extracted.diagram_page, exc,
        )


async def _load_existing_keys(db: AsyncSession, paper_id: int) -> ExistingQuestionKeys:
    """Every existing Question already linked to this paper (regardless
    of which batch/run created it, and regardless of status) -- so
    duplicate detection holds across re-parses, not just within one call.
    """
    rows = (
        await db.execute(
            select(
                Question.text, Question.order_index, Question.category, Question.source_page_start,
            ).where(
                Question.paper_source_id == paper_id
            )
        )
    ).all()
    return ExistingQuestionKeys(
        signatures={question_signature(text) for text, _, _, _ in rows if text},
        numbers={
            (category, order_index)
            for _, order_index, category, _ in rows
            if order_index and order_index > 0
        },
        pages={
            (order_index, page)
            for _, order_index, _, page in rows
            if order_index and order_index > 0 and page
        },
    )


async def _resolve_allowed_subjects(db: AsyncSession, paper: ExamPaperSource) -> List[str]:
    """The closed subject list a paper's questions may be classified
    against -- resolved from the EXISTING ExamSubject table, never
    invented. If the paper is already tied to one specific subject
    (exam_subject_id set -- e.g. a standalone Physics paper), only that
    subject's name is allowed, so a mixed/combined-booklet paper can
    never get a question mis-tagged to a sibling subject. Otherwise every
    subject configured for the paper's exam is allowed (e.g. a full NEET
    mock booklet covering Physics+Chemistry+Biology).
    """
    if paper.exam_subject_id is not None:
        subject = await db.get(ExamSubject, paper.exam_subject_id)
        return [subject.name] if subject else []
    result = await db.execute(
        select(ExamSubject.name).where(ExamSubject.exam_id == paper.exam_id)
    )
    return [name for (name,) in result.all()]


@dataclass
class PersistResult:
    """Summary of one persist_parsed_paper() call -- returned to
    POST /admin/papers/{id}/parse (app/routers/paper_ingestion.py), which
    maps it onto its own response schema (see
    app/schemas/paper_source.py::ParsePaperResponse)."""

    batch_id: Optional[int]
    created_count: int
    skipped_duplicate_count: int
    total_extracted_count: int
    needs_review_count: int
    chunk_errors: List[str]


async def discard_draft_questions(db: AsyncSession, paper_id: int) -> int:
    """Deletes every still-"draft" Question row for this paper -- commit-
    free, same contract as persist_parsed_paper (caller commits). Returns
    the number of rows deleted.

    Exists to unblock a clean re-parse after fixing the extraction
    pipeline (better chunking/prompt/force_page_images): is_duplicate()
    above matches an incoming extraction against EVERY existing Question
    for this paper_source_id by (subject, question_number), regardless of
    status -- so as long as an old, badly-transcribed draft for "Math
    Q.1" still exists, a re-parse's newly-corrected "Math Q.1" is
    detected as a duplicate and silently dropped, never replacing it.
    Clearing the bad drafts first (this function) lets the next
    POST /{id}/parse actually create fresh rows instead of skipping them.

    Deliberately narrower than "delete every question for this paper":
    only status="draft" rows are touched. An already-approved question is
    reviewed, real content -- this never removes one, matching the same
    principle DELETE /admin/papers/{id} already enforces (a paper with
    real batches/questions is never silently discarded). Correcting an
    approved question, if ever needed, stays a deliberate manual edit via
    PUT /{paper_id}/questions/{question_id}, not a side effect of this
    bulk op.
    """
    result = await db.execute(
        delete(Question).where(
            Question.paper_source_id == paper_id,
            Question.status == "draft",
        )
    )
    return result.rowcount or 0


async def persist_parsed_paper(
    db: AsyncSession,
    exam_paper_id: int,
    *,
    allowed_chapters: Optional[List[str]] = None,
    force_page_images: bool = False,
) -> PersistResult:
    """Core, commit-free implementation -- same contract as
    fetch_and_extract() in app/services/paper_ingestion.py: mutates `db`'s
    session (adds the batch + questions, may update `paper`'s status) but
    never calls db.commit() itself, so a caller (e.g. a future route) can
    commit inside its own transaction. See parse_and_persist_paper() below
    for a self-contained, committing convenience wrapper.

    allowed_chapters: the closed chapter list to classify against -- see
    the module docstring's "Known gap" note: there is no existing Chapter
    table to resolve this from automatically (unlike allowed_subjects),
    so the caller must supply it. An empty/omitted list means every
    question's chapter comes back null + needs_review=True, which is the
    correct, safe behaviour per rules 3/5/6 -- never a table to invent
    chapters from.

    force_page_images: when True, every page this paper has is treated as
    if it were flagged likely_garbled -- see flagged_pages below and
    ParsePaperRequest.force_page_images's docstring for why the default
    likely_scanned/likely_garbled heuristic misses math/physics/chemistry
    content whose characters decoded fine but whose reading order didn't.
    Every chunk then gets its covering page(s) rendered and attached to
    its Gemini call, same code path as the existing narrower fallback --
    just applied unconditionally instead of gated on the text-quality
    flags.

    Raises PaperParserError if the paper/exam doesn't exist or the paper
    hasn't reached a parseable state (must have been fetched -- status
    "fetched"/"parsing"/"parsed"; "parsed" is allowed so a paper can be
    re-parsed, e.g. after adding more allowed_chapters, without needing
    special-case status handling -- duplicate protection makes a re-run
    safe). Individual chunk extraction failures (PaperExtractionError)
    do NOT abort the whole paper -- they're collected into
    PersistResult.chunk_errors and whatever chunks *did* succeed are
    still persisted, mirroring AIQuestionBatch's existing "partial"
    status semantics.
    """
    paper = await db.get(ExamPaperSource, exam_paper_id)
    if paper is None:
        raise PaperParserError(f"ExamPaperSource {exam_paper_id} not found")
    if paper.status not in ("fetched", "parsing", "parsed"):
        raise PaperParserError(
            f"Paper {exam_paper_id} is not ready to parse (status={paper.status!r}) "
            "-- it must be fetched first (POST /admin/papers/{id}/fetch)"
        )

    exam = await db.get(Exam, paper.exam_id)
    if exam is None:
        raise PaperParserError(f"Exam {paper.exam_id} for paper {exam_paper_id} not found")

    # AIQuestionBatch.owner_id is NOT NULL (every other batch -- AI
    # generation, chat -- always has a real creating admin), but
    # ExamPaperSource.owner_id is nullable (ON DELETE SET NULL if that
    # admin's account is later removed). Guard explicitly rather than
    # letting this surface as an opaque IntegrityError from the flush
    # below.
    if paper.owner_id is None:
        raise PaperParserError(
            f"Paper {exam_paper_id} has no owner_id (its original owner may have "
            "been deleted) -- AIQuestionBatch.owner_id is required, so this paper "
            "cannot be parsed until it's reassigned to an owner"
        )

    allowed_subjects = await _resolve_allowed_subjects(db, paper)
    allowed_chapters = list(allowed_chapters or [])

    chunks = await get_paper_chunks(db, exam_paper_id)
    if not chunks:
        raise PaperParserError(f"No chunks produced for paper {exam_paper_id} -- nothing to parse")

    # Pages this paper's text extraction already flagged as
    # likely_scanned/likely_garbled (see app/services/paper_ingestion.py)
    # -- re-derived from the already-saved extracted-text file rather
    # than persisted anywhere, since it's the same kind of transient/
    # derived-at-read-time info the scanned-page warning already was
    # before this fallback existed. Deliberately NOT a second
    # extract_pdf_text() pass over the raw PDF: the saved text is exactly
    # what those flags were computed from at fetch time, so reading it
    # back reproduces the same values without a full second PyMuPDF
    # parse of every page, and without any chance of the recomputed
    # flags diverging from what the admin was warned about at fetch time.
    # Used below to decide which chunks get a page-image attached to
    # their Gemini call (app/services/paper_extraction.py's "Page-image
    # fallback").
    flagged_pages: Set[int] = set()
    if paper.extracted_text_path:
        try:
            with open(paper.extracted_text_path, "r", encoding="utf-8") as fh:
                extracted_text = fh.read()
            page_infos = page_infos_from_extracted_text(extracted_text)
            if force_page_images:
                # Every page gets the image fallback, regardless of the
                # likely_scanned/likely_garbled flags -- see this
                # function's own force_page_images docstring for why
                # those flags miss scrambled-reading-order math content.
                flagged_pages = {p["page_no"] for p in page_infos}
            else:
                flagged_pages = {
                    p["page_no"] for p in page_infos
                    if p.get("likely_scanned") or p.get("likely_garbled")
                }
            # Always union in pages that look like they hold a List-I/
            # List-II matching-question table, regardless of
            # force_page_images/the OCR-quality flags above -- see
            # _pages_with_matching_tables' own docstring for why that
            # table shape needs the image fallback even when its
            # characters decoded perfectly cleanly.
            flagged_pages |= _pages_with_matching_tables(extracted_text)
        except OSError as exc:
            logger.warning(
                "Paper %s: could not re-derive flagged pages for the image "
                "fallback, continuing without it: %s", exam_paper_id, exc,
            )

    # Also union in every page with at least one embedded raster image
    # (see pages_with_embedded_images' own docstring) -- a page that
    # reads perfectly cleanly as plain text can still hold a diagram/
    # figure/graph a question depends on, and without its image
    # attached to the Gemini call, has_diagram could be set true with no
    # image ever available to crop a diagram_bbox out of. Cheap PyMuPDF
    # scan, not gated on force_page_images/OCR-quality at all -- same
    # "checked independently and unioned in regardless" treatment
    # _pages_with_matching_tables already gets above, for the same
    # reason (a different, orthogonal signal for needing the image).
    if paper.raw_pdf_path:
        try:
            flagged_pages |= await run_in_threadpool(pages_with_embedded_images, paper.raw_pdf_path)
        except Exception as exc:
            logger.warning(
                "Paper %s: could not scan for embedded-image pages, "
                "continuing without it: %s", exam_paper_id, exc,
            )

    all_extracted: List[ExtractedQuestion] = []
    chunk_errors: List[str] = []
    for chunk in chunks:
        try:
            response = await extract_questions_from_chunk(
                chunk,
                exam_name=exam.name,
                allowed_subjects=allowed_subjects,
                allowed_chapters=allowed_chapters,
                pdf_path=paper.raw_pdf_path,
                flagged_pages=flagged_pages,
            )
        except PaperExtractionError as exc:
            chunk_errors.append(
                f"chunk {chunk.index} (pages {chunk.start_page}-{chunk.end_page}): {exc}"
            )
            continue
        all_extracted.extend(response.questions)

    existing_keys = await _load_existing_keys(db, paper.id)

    batch = AIQuestionBatch(
        owner_id=paper.owner_id,
        organization_id=paper.organization_id,
        # AIQuestionBatch.subject/difficulty are non-nullable single-value
        # columns designed for a single generate-request's fixed subject/
        # difficulty -- a paper can cover several subjects/difficulties at
        # once (one row per Question, not per batch, carries the real
        # per-question values), so these are best-effort summaries only,
        # never read for gating/validation anywhere downstream.
        subject=", ".join(allowed_subjects) if allowed_subjects else (paper.title or exam.name),
        difficulty="mixed",
        category=paper.title,
        question_types=[QUESTION_TYPE],
        requested_count=len(all_extracted),
        generated_count=0,  # filled in once questions are actually created below
        tags=["paper_ocr"],
        source="paper_ocr",
        paper_source_id=paper.id,
        status="generating",
    )
    db.add(batch)
    await db.flush()  # assigns batch.id without committing the transaction

    created_count = 0
    skipped_duplicate_count = 0
    needs_review_count = 0
    for extracted in all_extracted:
        if is_duplicate(extracted, existing_keys):
            skipped_duplicate_count += 1
            continue

        question = Question(**build_question_kwargs(extracted, paper=paper, batch_id=batch.id))
        db.add(question)
        created_count += 1
        if extracted.needs_review:
            needs_review_count += 1

        if extracted.has_diagram and extracted.diagram_bbox and extracted.diagram_page and paper.raw_pdf_path:
            await _attach_diagram_image(db, question, paper, extracted)

        # Register immediately so duplicates *within this same run*
        # (e.g. two chunks whose boundary overlapped) are also caught,
        # not just duplicates against rows from a previous run.
        existing_keys.signatures.add(question_signature(extracted.question_text))
        if extracted.question_number:
            existing_keys.numbers.add((extracted.subject, extracted.question_number))
            if extracted.source_page_start:
                existing_keys.pages.add((extracted.question_number, extracted.source_page_start))

    batch.generated_count = created_count
    if not all_extracted and not chunk_errors:
        batch.status = "failed"
        batch.error_message = "No questions were extracted from this paper's text"
    elif created_count == 0 and chunk_errors and skipped_duplicate_count == 0:
        batch.status = "failed"
        batch.error_message = "; ".join(chunk_errors)[:2000]
    elif chunk_errors:
        batch.status = "partial"
        batch.error_message = "; ".join(chunk_errors)[:2000]
    else:
        # Includes the "everything extracted was actually a duplicate"
        # case (created_count == 0, skipped_duplicate_count > 0) -- that
        # is duplicate protection working as intended on a re-run, not a
        # failure.
        batch.status = "completed"

    # Only ever moves the paper's lifecycle forward, and only once real
    # draft questions exist -- matches the "parsed" state's documented
    # meaning on ExamPaperSource ("questions have been created as draft
    # Question rows"). A re-parse that adds zero new questions (all
    # duplicates) leaves the paper's status exactly as it already was.
    if created_count > 0:
        paper.status = "parsed"
        paper.parsed_at = now_ist()

    logger.info(
        "Paper %s: batch %s (%s) -- %d created, %d duplicate(s) skipped, "
        "%d needs review, %d chunk error(s)",
        exam_paper_id,
        batch.id,
        batch.status,
        created_count,
        skipped_duplicate_count,
        needs_review_count,
        len(chunk_errors),
    )

    return PersistResult(
        batch_id=batch.id,
        created_count=created_count,
        skipped_duplicate_count=skipped_duplicate_count,
        total_extracted_count=len(all_extracted),
        needs_review_count=needs_review_count,
        chunk_errors=chunk_errors,
    )


async def parse_and_persist_paper(
    exam_paper_id: int,
    *,
    allowed_chapters: Optional[List[str]] = None,
    force_page_images: bool = False,
) -> PersistResult:
    """Self-contained convenience wrapper: opens its own AsyncSessionLocal
    session (same standalone-callable convention as parse_paper() in
    app/services/paper_parser.py), calls persist_parsed_paper(), and
    commits -- for callers that own no transaction of their own (a
    script, a background task, a future batch-processing stage).

    NOT what the admin route uses: POST /admin/papers/{id}/parse (see
    app/routers/paper_ingestion.py) calls persist_parsed_paper(db, ...)
    directly and commits itself, the same way POST .../fetch calls
    fetch_and_extract() directly rather than a self-contained version of
    it -- so a status change and its triggering request are never split
    across two transactions the route doesn't control.
    """
    async with AsyncSessionLocal() as db:
        result = await persist_parsed_paper(
            db, exam_paper_id,
            allowed_chapters=allowed_chapters,
            force_page_images=force_page_images,
        )
        await db.commit()
        return result
