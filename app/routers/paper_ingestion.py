"""Admin endpoints for previous-year paper ingestion.

Flow (this slice):
    POST /admin/papers            -- register a paper (exam/year/source
                                      URL, pasted by the admin or picked
                                      from discovery-search results in a
                                      later slice) as status="discovered"
    POST /admin/papers/{id}/fetch -- downloads the PDF and extracts its
                                      text layer (app/services/
                                      paper_ingestion.py); status moves to
                                      "fetched" (ready for structured
                                      parsing) or "failed"
    POST /admin/papers/{id}/parse -- turns the fetched paper's extracted
                                      text into draft Questions grouped
                                      under one AIQuestionBatch(source=
                                      "paper_ocr") -- chunking (app/
                                      services/paper_parser.py), Gemini
                                      structured extraction (app/services/
                                      paper_extraction.py), and persistence
                                      (app/services/paper_persistence.py);
                                      status moves to "parsed" once at
                                      least one draft Question is created,
                                      or stays as-is if a re-run added
                                      nothing new (see duplicate
                                      protection in paper_persistence.py)
    DELETE /admin/papers/{id}/questions/drafts
                                   -- bulk-discards every still-"draft"
                                      Question for this paper, so a
                                      re-parse (after fixing the pipeline,
                                      e.g. force_page_images=True) isn't
                                      blocked by an old bad draft matching
                                      as a duplicate (see is_duplicate() in
                                      app/services/paper_persistence.py).
                                      Never touches already-approved rows.
    GET  /admin/papers            -- list, scoped like every other admin
                                      resource (scope_owned)
    GET  /admin/papers/{id}       -- one paper's current state
    DELETE /admin/papers/{id}     -- discard an ingestion record. By
                                      default only allowed before it's
                                      produced a batch (once questions
                                      exist, deleting a paper must not
                                      silently orphan them); pass
                                      ?force=true to explicitly delete the
                                      paper AND every batch/question it
                                      produced (drafts and approved alike)
                                      in one go instead
"""
import asyncio
import logging
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.exam import Exam, ExamSubject
from app.models.paper_source import ExamPaperSource
from app.models.quiz import AIQuestionBatch, Question
from app.models.user import User
from app.core.security import get_super_admin_user
from app.schemas.paper_source import (
    ApplyAnswerKeyRequest,
    ApplyAnswerKeyResponse,
    AutoExtractAnswerKeyRequest,
    AutoExtractAnswerKeyResponse,
    AutoImportBulkRequest,
    AutoImportBulkResponse,
    AutoImportRequest,
    AutoImportResponse,
    AutoImportSourceOut,
    DiscardDraftQuestionsResponse,
    ExamPaperSourceCreate,
    ExamPaperSourceOut,
    PaperQuestionOut,
    PaperQuestionUpdate,
    ParsePaperRequest,
    ParsePaperResponse,
)
from app.services.answer_key_extraction import AnswerKeyExtractionError, auto_extract_and_apply_answer_key
from app.services.answer_key_matching import AnswerKeyEntry, apply_answer_key_to_paper
from app.services.auto_import import AutoImportError, resolve_and_register, resolve_and_register_range, run_auto_import_job
from app.services.exam_sources import ADAPTERS
from app.services.paper_ingestion import fetch_and_extract
from app.services.paper_parser import PaperParserError
from app.services.paper_persistence import discard_draft_questions, persist_parsed_paper
from app.services.rbac import scope_owned

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/papers", tags=["Previous-Year Paper Ingestion"])


async def _get_owned_paper_or_404(db: AsyncSession, paper_id: int, current_user: User) -> ExamPaperSource:
    paper = (await db.execute(
        scope_owned(select(ExamPaperSource).where(ExamPaperSource.id == paper_id), ExamPaperSource, current_user)
    )).scalar_one_or_none()
    if not paper:
        raise HTTPException(404, "Paper not found")
    return paper


# ── Automatic Official Import (Exam + Year -> resolver -> register ──
#      -> fetch -> parse, all server-side; see app/services/
#      exam_sources/ and app/services/auto_import.py)
#
# Declared BEFORE the "/{paper_id}" routes below so "/auto-import" and
# "/auto-import/sources" are matched as their own static routes rather
# than falling into "/{paper_id}" and failing int conversion.

@router.get("/auto-import/sources", response_model=list[AutoImportSourceOut])
async def list_auto_import_sources(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Every exam that currently has a registered automatic-import
    adapter (app/services/exam_sources/__init__.py::ADAPTERS) -- lets the
    Super Admin frontend show the "Start Automatic Import" panel only
    for exams that actually support it (today: JEE Advanced only). An
    exam not in this list still works fine through the existing manual
    "Register Paper" (paste a URL) flow.
    """
    if not ADAPTERS:
        return []
    result = await db.execute(select(Exam).where(Exam.slug.in_(ADAPTERS.keys())))
    exams = result.scalars().all()
    return [
        AutoImportSourceOut(exam_id=exam.id, exam_slug=exam.slug, exam_name=exam.name)
        for exam in exams
    ]


@router.post("/auto-import", response_model=AutoImportResponse, status_code=201)
async def start_auto_import(
    data: AutoImportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Super Admin picks only Exam + Year. This resolves that exam's
    official previous-year paper(s) via its registered adapter, registers
    each as an ExamPaperSource (reusing an already-registered row instead
    of duplicating it if this exam/year was imported before), and
    schedules the EXISTING fetch -> parse pipeline for each one as a
    background task -- so this request returns immediately with the
    registered (still status="discovered") rows rather than blocking on
    the PDF download + Gemini extraction, which is exactly what
    POST /{paper_id}/fetch and /{paper_id}/parse already do synchronously
    when triggered by hand.

    The frontend should re-list / re-fetch these papers (GET
    /admin/papers or GET /admin/papers/{id}) to watch status advance from
    discovered -> fetching -> fetched -> parsing -> parsed (or failed),
    same as it already does after a manual fetch/parse call.

    Never auto-approves or auto-publishes anything -- the resulting draft
    questions land in exactly the same Super Admin review queue
    (GET /admin/papers/{id}/questions) as a manually-registered paper's
    do, with the same needs_review/approve/reject workflow.
    """
    exam = await db.get(Exam, data.exam_id)
    if not exam:
        raise HTTPException(400, "Exam not found")

    try:
        papers = await resolve_and_register(db, exam=exam, year=data.year, current_user=current_user)
    except AutoImportError as exc:
        raise HTTPException(422, str(exc))

    if not papers:
        raise HTTPException(
            404,
            f"No official {exam.name} paper(s) could be found for {data.year} on the "
            "official source -- it may not be published yet, or this year is outside "
            "the archive's coverage. You can still register a paper manually if you "
            "have a direct URL.",
        )

    for paper in papers:
        if paper.status == "discovered":
            # Fire-and-forget background task -- same asyncio.create_task
            # pattern app/main.py already uses for its own background
            # loops (this project has no Celery/RQ). Only scheduled for
            # papers actually still at "discovered": a paper reused from
            # an earlier auto-import call (see resolve_and_register) may
            # already be fetched/parsed/failed, and re-running the job
            # for it here would just redundantly repeat work an admin may
            # have already reviewed/corrected by hand.
            asyncio.create_task(run_auto_import_job(paper.id))
            logger.info("Auto-import: scheduled background fetch+parse for paper %s", paper.id)

    return AutoImportResponse(exam_id=exam.id, year=data.year, papers=papers)


@router.post("/auto-import/bulk", response_model=AutoImportBulkResponse, status_code=201)
async def start_auto_import_bulk(
    data: AutoImportBulkRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Super Admin picks only Exam + a year RANGE (e.g. JEE Main
    2002-2026) instead of triggering POST /auto-import one year at a
    time. Resolves and registers every year in [start_year, end_year] via
    resolve_and_register_range (app/services/auto_import.py) in a single
    call, then schedules the same background fetch+parse job
    (run_auto_import_job) for each newly-registered (still
    status="discovered") paper -- identical per-paper scheduling rule as
    start_auto_import above, just looped across the whole range.

    A year with nothing published for this exam contributes nothing and
    is never an error (see resolve_and_register_range's own docstring),
    so a wide/approximate range like 2002-2026 is always safe to pass --
    this is what lets the request return the full run's rows in one
    response instead of the admin having to pick Exam + Year over and
    over.

    The frontend should re-list / re-fetch these papers (GET
    /admin/papers or GET /admin/papers/{id}) to watch each one's status
    advance, exactly like it already does after POST /auto-import or a
    manual fetch/parse call.
    """
    exam = await db.get(Exam, data.exam_id)
    if not exam:
        raise HTTPException(400, "Exam not found")

    try:
        papers = await resolve_and_register_range(
            db, exam=exam, start_year=data.start_year, end_year=data.end_year, current_user=current_user
        )
    except AutoImportError as exc:
        raise HTTPException(422, str(exc))

    if not papers:
        raise HTTPException(
            404,
            f"No official {exam.name} paper(s) could be found for "
            f"{data.start_year}-{data.end_year} on the official source -- "
            "none of these years may be published yet, or the whole range "
            "is outside the archive's coverage. You can still register a "
            "paper manually if you have a direct URL.",
        )

    for paper in papers:
        if paper.status == "discovered":
            # Same fire-and-forget scheduling rule as start_auto_import:
            # only papers still at "discovered" get a fresh job, so a
            # paper reused from an earlier import (this call or a prior
            # one) doesn't get redundantly re-fetched/re-parsed.
            asyncio.create_task(run_auto_import_job(paper.id))
            logger.info("Auto-import (bulk): scheduled background fetch+parse for paper %s", paper.id)

    return AutoImportBulkResponse(
        exam_id=exam.id, start_year=data.start_year, end_year=data.end_year, papers=papers
    )


@router.post("", response_model=ExamPaperSourceOut, status_code=201)
async def register_paper(
    data: ExamPaperSourceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Registers a candidate previous-year paper for ingestion. Doesn't
    fetch anything yet -- see POST /{id}/fetch -- so a bad/typo'd URL is
    cheap to catch and re-edit before any network call is made."""
    exam = await db.get(Exam, data.exam_id)
    if not exam:
        raise HTTPException(400, "Exam not found")
    if data.exam_subject_id is not None:
        subject = await db.get(ExamSubject, data.exam_subject_id)
        if not subject or subject.exam_id != data.exam_id:
            raise HTTPException(400, "Exam subject not found for this exam")

    paper = ExamPaperSource(
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        exam_id=data.exam_id,
        exam_subject_id=data.exam_subject_id,
        year=data.year,
        shift=data.shift,
        title=data.title or f"{exam.name} {data.year}" + (f" ({data.shift})" if data.shift else ""),
        source_url=data.source_url,
        source_domain=urlparse(data.source_url).netloc or None,
        answer_key_url=data.answer_key_url,
        status="discovered",
    )
    db.add(paper)
    await db.commit()
    await db.refresh(paper)
    return paper


@router.get("", response_model=list[ExamPaperSourceOut])
async def list_papers(
    exam_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    q = scope_owned(select(ExamPaperSource), ExamPaperSource, current_user)
    if exam_id is not None:
        q = q.where(ExamPaperSource.exam_id == exam_id)
    q = q.order_by(ExamPaperSource.created_at.desc())
    return (await db.execute(q)).scalars().all()


@router.get("/{paper_id}", response_model=ExamPaperSourceOut)
async def get_paper(
    paper_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    return await _get_owned_paper_or_404(db, paper_id, current_user)


@router.post("/{paper_id}/fetch", response_model=ExamPaperSourceOut)
async def fetch_paper(
    paper_id: int,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Downloads the paper's PDF (and answer key, if given) and extracts
    its text layer. Safe to re-call after a failure -- each attempt
    re-fetches fresh rather than assuming a partial prior attempt left
    anything usable. Returns the updated paper; any non-fatal warnings
    (e.g. "N pages look scanned") are folded into the X-Ingestion-Warnings
    response header rather than the body, since ExamPaperSourceOut mirrors
    the stored row and scanned-page info isn't persisted state.
    """
    paper = await _get_owned_paper_or_404(db, paper_id, current_user)
    if paper.status in ("fetching", "parsing"):
        raise HTTPException(409, "This paper is already being fetched/parsed")

    warnings = await fetch_and_extract(paper)
    await db.commit()
    await db.refresh(paper)

    if warnings:
        logger.info("Paper %s fetch warnings: %s", paper_id, "; ".join(warnings))
        # HTTP header values must be Latin-1 encodable; warning text can
        # come from scraped PDF/page content that includes typographic
        # characters (e.g. "…", smart quotes, em dashes) which aren't.
        # Replace anything that can't survive that encoding instead of
        # letting it 500 the whole request.
        safe_warnings = " | ".join(warnings).encode("latin-1", errors="replace").decode("latin-1")
        response.headers["X-Ingestion-Warnings"] = safe_warnings
    return paper


@router.post("/{paper_id}/parse", response_model=ParsePaperResponse)
async def parse_paper(
    paper_id: int,
    data: Optional[ParsePaperRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Turns a fetched paper's already-extracted text into draft Questions,
    grouped under one AIQuestionBatch(source="paper_ocr") -- the
    structured-extraction step (app/services/paper_extraction.py) plus
    persistence (app/services/paper_persistence.py) that POST
    /{id}/fetch's docstring flagged as the next slice.

    Safe to re-call on an already-parsed paper (e.g. after widening
    allowed_chapters) -- duplicate protection in persist_parsed_paper
    means a re-run only ever adds genuinely new questions, never the same
    one twice (see is_duplicate() in app/services/paper_persistence.py).
    NOTE: that same duplicate protection matches against a paper's
    EXISTING drafts too, regardless of how bad they are -- if an earlier
    draft was extracted before a pipeline fix (e.g. before
    force_page_images existed), it will make a corrected re-parse's
    output look like a duplicate and get it silently skipped. Call
    DELETE /{paper_id}/questions/drafts first in that situation.

    Never auto-publishes anything: every created Question lands with
    status="draft" and no correct_option/correct_options is ever set here
    -- an admin must still review and approve before these questions can
    be added to a quiz, exactly like any other AI-produced batch. No new
    subject or chapter is ever created either -- both are only ever
    assigned from the paper's existing ExamSubject(s) and from the
    caller-supplied allowed_chapters list respectively; anything else
    comes back null with needs_review=True (see
    app/schemas/paper_extraction.py::validate_against_allowed()).
    """
    paper = await _get_owned_paper_or_404(db, paper_id, current_user)

    if not paper.extracted_text_path:
        raise HTTPException(
            409,
            "This paper's PDF text hasn't been extracted yet -- fetch it "
            "first (POST /admin/papers/{id}/fetch)",
        )
    if paper.status not in ("fetched", "parsing", "parsed"):
        raise HTTPException(
            409,
            f"This paper isn't ready to parse (status={paper.status!r}) -- "
            "fetch it first (POST /admin/papers/{id}/fetch)",
        )

    allowed_chapters = data.allowed_chapters if data is not None else None
    force_page_images = data.force_page_images if data is not None else False
    try:
        result = await persist_parsed_paper(
            db, paper_id,
            allowed_chapters=allowed_chapters,
            force_page_images=force_page_images,
        )
    except PaperParserError as exc:
        raise HTTPException(422, str(exc))

    await db.commit()

    batch_status = "failed"
    error_message: Optional[str] = None
    if result.batch_id is not None:
        batch = await db.get(AIQuestionBatch, result.batch_id)
        if batch is not None:
            batch_status = batch.status
            error_message = batch.error_message

    if result.chunk_errors:
        logger.info("Paper %s parse chunk errors: %s", paper_id, "; ".join(result.chunk_errors))

    return ParsePaperResponse(
        paper_id=paper_id,
        batch_id=result.batch_id,
        status=batch_status,
        total_questions=result.total_extracted_count,
        created_questions=result.created_count,
        needs_review=result.needs_review_count,
        duplicate_questions=result.skipped_duplicate_count,
        chunk_errors=result.chunk_errors,
        error_message=error_message,
    )


@router.delete("/{paper_id}/questions/drafts", response_model=DiscardDraftQuestionsResponse)
async def discard_paper_draft_questions(
    paper_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Bulk-discards every still-status="draft" Question for this paper,
    so the next POST /{paper_id}/parse (typically with
    force_page_images=True after fixing a bad extraction) isn't blocked
    by an old draft matching on (subject, question_number) and getting
    treated as a duplicate -- see is_duplicate()/discard_draft_questions()
    in app/services/paper_persistence.py for the full mechanism.

    Never deletes an already-"approved" question -- that's reviewed, real
    content and is untouched by this route (matches DELETE /{paper_id}'s
    own "never silently orphan real questions" rule above). If an
    approved question needs correcting, that's still a manual edit via
    PUT /{paper_id}/questions/{question_id}, not a side effect of this
    bulk op.

    This does NOT re-parse anything itself -- call POST
    /{paper_id}/parse again afterwards to actually create the corrected
    questions.
    """
    await _get_owned_paper_or_404(db, paper_id, current_user)
    discarded_count = await discard_draft_questions(db, paper_id)
    await db.commit()
    logger.info("Paper %s: discarded %d draft question(s)", paper_id, discarded_count)
    return DiscardDraftQuestionsResponse(paper_id=paper_id, discarded_count=discarded_count)


@router.delete("/{paper_id}", status_code=204)
async def delete_paper(
    paper_id: int,
    force: bool = Query(
        False,
        description=(
            "When true, also deletes every AIQuestionBatch and Question "
            "(draft AND approved) this paper produced, instead of "
            "refusing. Irreversible -- approved questions are real, "
            "reviewed content and this permanently discards them along "
            "with the paper's provenance."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Without ?force=true: only allowed before this paper has produced
    any batch/questions -- once ingestion has actually created draft
    Questions, deleting the source record would orphan their provenance
    (paper_source_id would just SET NULL, silently erasing the audit
    trail) rather than cleanly undoing anything, so it's blocked instead.
    Discarding drafts first (DELETE /{paper_id}/questions/drafts) is NOT
    enough to unblock this on its own -- that only clears Question rows,
    never the AIQuestionBatch row(s) a parse run created, which this
    check also looks at; use ?force=true (below) once you actually want
    the batch(es) gone too.

    With ?force=true: deletes the paper's AIQuestionBatch row(s), every
    Question tied to this paper_source_id regardless of status (draft AND
    approved), then the paper itself -- an explicit, irreversible
    override for when the admin genuinely wants this paper gone entirely,
    not just its bad drafts cleared for a re-parse.
    """
    paper = await _get_owned_paper_or_404(db, paper_id, current_user)

    if force:
        await db.execute(delete(Question).where(Question.paper_source_id == paper_id))
        await db.execute(delete(AIQuestionBatch).where(AIQuestionBatch.paper_source_id == paper_id))
        await db.delete(paper)
        await db.commit()
        logger.info("Paper %s: force-deleted (paper + its batches + all questions)", paper_id)
        return

    # Only needs to know whether at least one batch exists for this paper
    # -- NOT fetch a single unique row, which is what scalar_one_or_none()
    # actually enforces. A paper re-parsed more than once (discard drafts,
    # then re-parse -- a normal, supported flow, see POST /{id}/parse's
    # own docstring) has MORE than one AIQuestionBatch row, and
    # scalar_one_or_none() raised MultipleResultsFound instead of doing
    # its intended existence check. .first() is correct here: any match
    # at all is enough to block the delete.
    has_batches = (await db.execute(
        select(AIQuestionBatch.id).where(AIQuestionBatch.paper_source_id == paper_id)
    )).scalars().first()
    if has_batches:
        raise HTTPException(
            409,
            "This paper has already produced draft questions -- discard "
            "those first, or call DELETE /admin/papers/{id}?force=true to "
            "delete the paper and its batches/questions together",
        )
    await db.delete(paper)
    await db.commit()


@router.post("/{paper_id}/answer-key", response_model=ApplyAnswerKeyResponse)
async def apply_answer_key(
    paper_id: int,
    data: ApplyAnswerKeyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Applies an official answer key to this paper's already-ingested
    questions -- the one route that may ever set
    answer_source="official_key" (app/services/answer_key_matching.py).

    Deterministic lookup only: no LLM is called, no answer is solved,
    inferred or defaulted. A question is answered only when the supplied
    key has exactly one unambiguous entry for its (subject,
    question_number) naming a real option of that specific question;
    everything else keeps whatever correct_option it already had and is
    flagged needs_review. See match_answer_key() for the exact rules.

    Matching is scoped by subject because a real mixed-subject booklet
    restarts numbering per subject (the fetched JEE Advanced 2025 Paper 1
    has Mathematics, Physics and Chemistry each numbered 1-16) -- the
    same scoping rule duplicate detection already uses.

    Note this deliberately does NOT gate on paper.status: an answer key
    is often published separately from (and later than) the paper itself,
    so it must be appliable whenever the questions exist, including
    re-applying a corrected key after an earlier bad transcription.

    It DOES implicitly skip already-approved questions (see
    apply_answer_key_to_paper's own docstring) -- once a question has
    been approved its review is done, and this route must never silently
    overwrite an already-verified correct_option just because a key was
    re-applied afterwards.
    """
    await _get_owned_paper_or_404(db, paper_id, current_user)

    entries = [
        AnswerKeyEntry(
            question_number=e.question_number,
            option=e.option,
            subject=e.subject,
        )
        for e in data.entries
    ]
    summary = await apply_answer_key_to_paper(db, paper_id, entries)
    await db.commit()

    logger.info(
        "Paper %s answer key applied: %d matched, %d unmatched of %d",
        paper_id, summary["matched"], summary["unmatched"], summary["total"],
    )
    return ApplyAnswerKeyResponse(paper_id=paper_id, **summary)


@router.post("/{paper_id}/answer-key/auto-extract", response_model=AutoExtractAnswerKeyResponse)
async def auto_extract_answer_key(
    paper_id: int,
    data: Optional[AutoExtractAnswerKeyRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Automatically transcribes this paper's OWN trailing answer-key
    section (the one printed at the end of many previous-year paper PDFs
    themselves, after the last question) and applies it to this paper's
    already-ingested questions -- the automatic counterpart to POST
    /{paper_id}/answer-key above, for when there's no separate,
    already-structured key to hand-type.

    Still deterministic at the matching layer: Gemini only transcribes
    what the key's own text says (app/services/answer_key_extraction.py)
    -- it never solves, infers, or guesses an answer -- and the resulting
    entries are applied through the exact same
    apply_answer_key_to_paper() matcher POST /{paper_id}/answer-key uses,
    with the exact same unambiguous-match-or-flag-needs_review rules (see
    app/services/answer_key_matching.py). The only difference from the
    manual endpoint is where the (subject, question_number, answer) rows
    come from -- transcribed from this paper's own PDF instead of typed
    by the admin.

    key_found=false in the response (with everything else 0) means no
    answer-key section could be located/confirmed in this paper's own
    text -- not an error, just "nothing to apply here"; the admin can
    still fall back to POST /{paper_id}/answer-key by hand, or to a
    separately-hosted answer key via answer_key_url in a later slice.

    Same as the manual endpoint, this does NOT gate on paper.status and
    never touches an already-approved question -- see
    apply_answer_key_to_paper's own docstring.
    """
    await _get_owned_paper_or_404(db, paper_id, current_user)

    kwargs = {}
    if data is not None and data.tail_page_count is not None:
        kwargs["tail_page_count"] = data.tail_page_count

    try:
        result = await auto_extract_and_apply_answer_key(db, paper_id, **kwargs)
    except AnswerKeyExtractionError as exc:
        raise HTTPException(422, str(exc))

    await db.commit()

    return AutoExtractAnswerKeyResponse(
        paper_id=paper_id,
        key_found=result.key_found,
        entries_extracted=result.entries_extracted,
        located_via=result.located_via,
        pages_used=result.pages_used,
        matched=result.matched,
        unmatched=result.unmatched,
        total=result.total,
    )


# ── Super Admin question review (app/schemas/paper_source.py::PaperQuestionOut/Update) ──
#
# Read/edit/approve/reject surface for the draft Questions one paper has
# already produced (via POST /{id}/parse above) -- deliberately separate
# from the AI Question Generator's own /admin/ai/drafts/* endpoints
# (app/routers/ai_admin.py) even though both ultimately touch the same
# Question rows: this gives the paper-review screen its own narrow
# read/update shape (PaperQuestionOut/PaperQuestionUpdate) instead of
# reusing or modifying that unrelated feature's schemas/routes.
#
# None of this touches extraction/chunking/matching (paper_extraction.py,
# paper_parser.py, paper_persistence.py, answer_key_matching.py) -- it's
# a plain read/update/status surface over Questions those modules already
# created, same as list_batch_questions/update_draft/approve_draft in
# ai_admin.py are for AI-generated ones.

async def _get_owned_paper_question_or_404(
    db: AsyncSession, paper_id: int, question_id: int, current_user: User
) -> Question:
    await _get_owned_paper_or_404(db, paper_id, current_user)
    q = (await db.execute(
        scope_owned(
            select(Question).where(Question.id == question_id, Question.paper_source_id == paper_id),
            Question,
            current_user,
        )
    )).scalar_one_or_none()
    if not q:
        raise HTTPException(404, "Question not found for this paper")
    return q


@router.get("/{paper_id}/questions", response_model=list[PaperQuestionOut])
async def list_paper_questions(
    paper_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Every question ingested from this paper, regardless of review
    status -- lets the review screen show drafts and already-approved
    questions together, same convention as GET
    /admin/ai/batches/{id}/questions."""
    await _get_owned_paper_or_404(db, paper_id, current_user)
    q = (
        scope_owned(select(Question).where(Question.paper_source_id == paper_id), Question, current_user)
        .order_by(Question.order_index, Question.id)
    )
    return (await db.execute(q)).scalars().all()


@router.put("/{paper_id}/questions/{question_id}", response_model=PaperQuestionOut)
async def update_paper_question(
    paper_id: int,
    question_id: int,
    data: PaperQuestionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Saves an admin's edits to one still-pending question (text,
    options, correct answer, subject, chapter, difficulty). Only reachable
    while the question is still a draft -- once approved/rejected, review
    is done and this is no longer the way to change it (matches
    update_draft's same draft-only rule in ai_admin.py).

    Only ever applies fields the request actually included
    (exclude_unset=True) -- this endpoint's schema is deliberately
    narrower than QuestionCreate specifically so an omitted field can
    never be mistaken for "clear this" the way a full-replace PUT would.
    """
    q = await _get_owned_paper_question_or_404(db, paper_id, question_id, current_user)
    if q.status != "draft":
        raise HTTPException(409, "This question has already been reviewed and can no longer be edited here")

    updates = data.model_dump(exclude_unset=True)
    new_options = updates["options"] if "options" in updates else q.options
    if "correct_option" in updates and updates["correct_option"] is not None:
        if not (0 <= updates["correct_option"] < len(new_options or [])):
            raise HTTPException(400, "correct_option must reference a valid option index")

    for field, value in updates.items():
        setattr(q, field, value)
    await db.commit()
    await db.refresh(q)
    return q


@router.post("/{paper_id}/questions/{question_id}/approve", response_model=PaperQuestionOut)
async def approve_paper_question(
    paper_id: int,
    question_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Approves one reviewed question. Requires a correct answer to
    already be set -- approving a question with no verified/admin-set
    answer would silently publish an unanswerable question, exactly the
    outcome the "never invent an answer, flag for review instead"
    convention (see app/services/answer_key_matching.py) exists to avoid
    at the ingestion step; this is the same rule enforced at the
    publish/approve step instead.
    """
    q = await _get_owned_paper_question_or_404(db, paper_id, question_id, current_user)
    if q.status != "draft":
        raise HTTPException(409, "This question has already been reviewed")
    if q.correct_option is None:
        raise HTTPException(400, "Set the correct answer before approving this question")
    q.status = "approved"
    await db.commit()
    await db.refresh(q)
    return q


@router.post("/{paper_id}/questions/{question_id}/reject", status_code=204)
async def reject_paper_question(
    paper_id: int,
    question_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_super_admin_user),
):
    """Rejects (permanently discards) one still-pending question -- the
    review screen's equivalent of DELETE /admin/ai/drafts/{id}, just
    named for what this screen's workflow actually is (review ->
    approve/reject) rather than a generic delete. Only reachable while
    still a draft, same as approve above; an already-approved question is
    a real bank question at that point and isn't touched by this route.
    """
    q = await _get_owned_paper_question_or_404(db, paper_id, question_id, current_user)
    if q.status != "draft":
        raise HTTPException(409, "Only a still-pending question can be rejected")
    await db.delete(q)
    await db.commit()
