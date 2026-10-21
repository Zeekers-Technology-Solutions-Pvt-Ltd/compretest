"""Connects the Official Exam Source Resolver (app/services/exam_sources/)
to the EXISTING paper ingestion pipeline (app/services/paper_ingestion.py
fetch_and_extract + app/services/paper_persistence.py
persist_parsed_paper) -- this module adds no new extraction/parsing
logic of its own, only the glue that:

    1. turns a resolved PaperSource into a registered ExamPaperSource row
       (register_resolved_paper) -- the exact same shape POST
       /admin/papers already creates for a hand-pasted URL, just filled
       in from the resolver instead of an admin typing it in.
    2. runs that row through the existing fetch -> parse pipeline in the
       background, without blocking the triggering HTTP request
       (run_auto_import_job) -- reusing the "self-contained, committing
       wrapper opens its own AsyncSessionLocal" convention
       parse_and_persist_paper() already established in
       paper_persistence.py, rather than inventing a second background-
       job mechanism. This project has no Celery/RQ (see app/main.py --
       background work is plain asyncio.create_task()), so that's the
       pattern followed here too: one asyncio.create_task() per paper,
       fired from the route after it returns the registered row(s), not
       an infinite polling loop.

No new status/lifecycle model: every state this job passes a paper
through (fetching/parsing/fetched/parsed/failed) is already a value
ExamPaperSource.status supports today (see that model's own lifecycle
docstring) -- fetch_and_extract/persist_parsed_paper already set it
correctly; this module only decides WHEN to call them and never invents
a parallel "queued/discovering/..." field.
"""
import logging
from typing import List
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.exam import Exam, ExamSubject
from app.models.paper_source import ExamPaperSource
from app.models.user import User
from app.services.exam_sources import PaperSource, SourceUnavailableError, get_source_adapter
from app.services.paper_ingestion import PdfFetchError, fetch_and_extract
from app.services.paper_parser import PaperParserError
from app.services.paper_persistence import persist_parsed_paper

logger = logging.getLogger(__name__)


class AutoImportError(RuntimeError):
    """Raised for a problem in resolving/registering papers -- the part
    of auto-import that happens synchronously, before the route returns
    (see start_auto_import below). Errors that happen later, during the
    background fetch/parse, are never raised past that point -- they are
    recorded on the paper's own status/error_message instead, same as
    every other paper ingestion failure already works (see
    run_auto_import_job)."""


async def resolve_and_register(
    db: AsyncSession,
    *,
    exam: Exam,
    year: int,
    current_user: User,
) -> List[ExamPaperSource]:
    """Resolves this exam+year's official papers (via its registered
    adapter) and registers each one as an ExamPaperSource, reusing
    whichever row already exists for a paper this resolver has already
    registered before (matched on exam_id + year + source_url -- the
    pdf_url itself, which is stable/unique per paper) instead of creating
    a duplicate on every "Start Import" click.

    Does NOT fetch/parse anything -- see run_auto_import_job for that;
    this function only ever creates/reuses the registration rows and
    commits them, mirroring POST /admin/papers's own commit boundary.

    Raises AutoImportError if this exam has no registered adapter (the
    route should already have checked this via GET
    /admin/papers/auto-import/sources, but this is re-checked here too
    rather than trusted blindly) or if the adapter's official source
    itself was unreachable (SourceUnavailableError, wrapped). Returns an
    empty list -- not an error -- if the adapter reached its source fine
    but found nothing published for this year yet.
    """
    adapter = get_source_adapter(exam.slug)
    if adapter is None:
        raise AutoImportError(
            f"No automatic official-source resolver is configured for "
            f"{exam.name!r} yet -- register this paper manually instead "
            f"(POST /admin/papers)."
        )

    try:
        found = await adapter.find_papers(year)
    except SourceUnavailableError as exc:
        raise AutoImportError(f"Official source unavailable: {exc}") from exc

    papers: List[ExamPaperSource] = []
    for source in found:
        papers.append(await _register_one(db, exam=exam, source=source, current_user=current_user))

    await db.commit()
    for paper in papers:
        await db.refresh(paper)
    return papers


async def resolve_and_register_range(
    db: AsyncSession,
    *,
    exam: Exam,
    start_year: int,
    end_year: int,
    current_user: User,
) -> List[ExamPaperSource]:
    """Same as resolve_and_register above, but loops every year from
    start_year to end_year (inclusive) in one call -- this is what lets
    an admin trigger a whole exam's history (e.g. JEE Main 2002-2026) in
    one click instead of picking Exam + Year over and over. A year with
    nothing published (too early, not released, outside the adapter's
    listing) simply contributes nothing -- never an error, same
    empty-result contract find_papers() already has -- so a wide/
    approximate range is always safe to pass.

    Commits once per year (reusing resolve_and_register's own commit) so
    a failure partway through a long range (e.g. the source going down
    on year 12 of 25) still leaves every year resolved so far persisted,
    rather than losing the whole batch. Raises AutoImportError only for
    the "this exam has no adapter at all" case (checked once, up front,
    so a 25-year loop doesn't get 25 identical failures) -- a single
    year's SourceUnavailableError is logged and skipped so one bad year
    doesn't abort the rest of the range.
    """
    adapter = get_source_adapter(exam.slug)
    if adapter is None:
        raise AutoImportError(
            f"No automatic official-source resolver is configured for "
            f"{exam.name!r} yet -- register papers manually instead "
            f"(POST /admin/papers)."
        )

    all_papers: List[ExamPaperSource] = []
    for year in range(start_year, end_year + 1):
        try:
            all_papers.extend(await resolve_and_register(db, exam=exam, year=year, current_user=current_user))
        except AutoImportError as exc:
            logger.warning("Auto-import range: year %s failed, skipping: %s", year, exc)
    return all_papers


async def _register_one(
    db: AsyncSession,
    *,
    exam: Exam,
    source: PaperSource,
    current_user: User,
) -> ExamPaperSource:
    existing = (
        await db.execute(
            select(ExamPaperSource).where(
                ExamPaperSource.exam_id == exam.id,
                ExamPaperSource.year == source.year,
                ExamPaperSource.source_url == source.pdf_url,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    # Only set when the adapter told us which subject this specific PDF
    # is (see PaperSource.exam_subject_slug's own docstring) -- a JEE
    # Advanced paper is a combined booklet (Physics+Chemistry+Maths in
    # one PDF) and leaves this None, same as before this field existed.
    # An unmatched slug (typo, or ExamSubject not seeded for this exam)
    # is silently left as None rather than raising -- registration must
    # never fail just because subject-tagging couldn't resolve.
    exam_subject_id = None
    if source.exam_subject_slug:
        exam_subject_id = (
            await db.execute(
                select(ExamSubject.id).where(
                    ExamSubject.exam_id == exam.id,
                    ExamSubject.slug == source.exam_subject_slug,
                )
            )
        ).scalar_one_or_none()

    paper = ExamPaperSource(
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        exam_id=exam.id,
        exam_subject_id=exam_subject_id,
        year=source.year,
        # Reuses the existing shift column (see its own docstring on
        # ExamPaperSource -- "e.g. 'Shift 1'") to carry "Paper 1"/
        # "Paper 2" instead of adding a new paper_type column: this is
        # the same kind of free-text "which sitting/section within the
        # year" label the column already exists for, and the spec is
        # explicit about not duplicating the existing model
        # unnecessarily.
        shift=source.paper_type,
        title=source.title,
        source_url=source.pdf_url,
        source_domain=urlparse(source.pdf_url).netloc or None,
        answer_key_url=source.answer_key_url,
        status="discovered",
    )
    db.add(paper)
    await db.flush()
    logger.info(
        "Auto-import: registered %s (exam=%s, year=%s) from %s",
        paper.title, exam.slug, source.year, source.source_url,
    )
    return paper


async def run_auto_import_job(paper_id: int) -> None:
    """Runs one registered paper through the EXISTING fetch -> parse
    pipeline to completion, entirely in the background -- fired via
    asyncio.create_task() right after the triggering route returns (see
    POST /admin/papers/auto-import in app/routers/paper_ingestion.py),
    never awaited by the request itself.

    Self-contained: opens its own AsyncSessionLocal and commits its own
    transactions, same convention as
    paper_persistence.py::parse_and_persist_paper -- a background task
    has no request-scoped `db` session to reuse.

    allowed_chapters is intentionally omitted (None) here: there is no
    existing Chapter/taxonomy table to resolve a closed list from
    automatically for an exam the admin hasn't configured one for (see
    persist_parsed_paper's own "Known gap" docstring), and inventing one
    would violate the same "never invent a chapter" rule the manual flow
    already enforces. Every question this produces simply comes back
    with chapter=null + needs_review=True until a Super Admin either
    supplies allowed_chapters via a manual re-parse or reviews them by
    hand -- the safe default, not a shortcut.

    Never raises -- any failure at any stage is recorded on the paper's
    own status="failed"/error_message (fetch_and_extract and
    persist_parsed_paper already do this correctly for their own
    failure modes; this function only adds a catch-all for anything
    those two don't already handle, e.g. the paper disappearing mid-job).
    """
    async with AsyncSessionLocal() as db:
        paper = await db.get(ExamPaperSource, paper_id)
        if paper is None:
            logger.warning("Auto-import job: paper %s no longer exists, skipping", paper_id)
            return

        try:
            warnings = await fetch_and_extract(paper)
            await db.commit()
            await db.refresh(paper)
            if warnings:
                logger.info("Auto-import paper %s fetch warnings: %s", paper_id, "; ".join(warnings))
        except PdfFetchError as exc:
            paper.status = "failed"
            paper.error_message = str(exc)
            await db.commit()
            logger.warning("Auto-import paper %s: PDF fetch failed: %s", paper_id, exc)
            return
        except Exception as exc:  # noqa: BLE001 -- background job, must never crash silently
            logger.exception("Auto-import paper %s: fetch step raised unexpectedly", paper_id)
            paper.status = "failed"
            paper.error_message = f"Unexpected error during fetch: {exc}"
            await db.commit()
            return

        if paper.status != "fetched":
            # fetch_and_extract already recorded the specific failure
            # (bad PDF, no extractable text, etc.) on the paper itself --
            # nothing more to do here.
            return

        try:
            await persist_parsed_paper(db, paper_id, allowed_chapters=None, force_page_images=False)
            await db.commit()
        except PaperParserError as exc:
            paper.status = "failed"
            paper.error_message = str(exc)
            await db.commit()
            logger.warning("Auto-import paper %s: parse failed: %s", paper_id, exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Auto-import paper %s: parse step raised unexpectedly", paper_id)
            paper.status = "failed"
            paper.error_message = f"Unexpected error during parse: {exc}"
            await db.commit()
