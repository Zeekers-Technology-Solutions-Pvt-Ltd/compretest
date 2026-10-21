"""Official Exam Source Resolver -- exam-specific adapters that find
publicly-published previous-year paper PDFs on an exam's own official
website, for automatic ingestion (see app/routers/paper_ingestion.py's
POST /admin/papers/auto-import).

Deliberately NOT a universal scraper: there is no search step here, no
"find any website that looks right". Each adapter hard-codes the one
official domain/URL pattern for its exam (verified by hand against the
live site before being written -- see each adapter's own docstring for
the source used), and only ever returns a PaperSource whose pdf_url it
has independently confirmed actually resolves to a real PDF (see
base.py::ExamSourceAdapter.find_papers's contract) -- never a
best-guess URL for a year/paper that hasn't been checked.

Three adapters exist today:
  - JEEAdvancedSource (jee_advanced.py) -- guess-then-confirm against a
    predictable filename pattern on jeeadv.ac.in.
  - UPSCSource (upsc.py) -- a different but equally strict approach:
    upsc.gov.in has no predictable filename pattern, but it does publish
    one permanent listing page, so this adapter fetches that ONE known
    page and extracts real links from it rather than guessing a
    filename. Both approaches satisfy the same rule -- never return a
    pdf_url that wasn't independently confirmed against the exam's own
    official site.
  - JEEMainSource (jee_main.py) -- same known-listing-page approach as
    UPSCSource, but its listing page is NOT an official NTA domain (see
    that module's own "TRUST CAVEAT" docstring for why one doesn't
    exist for JEE Main) -- it's a hand-verified third-party JEE-prep
    site's page instead. Every link is still independently confirmed to
    resolve to a real PDF, and every resulting paper still goes through
    the same never-auto-approve review pipeline as any other source.

Other exams in this codebase's seed list (NEET, CUET, CAT, TNPSC, SSC,
IBPS, SBI, RRB, ...) do NOT have an adapter yet -- either their official
source has no stable, permanently-archived URL/page to resolve against
(e.g. NEET/CUET's NTA papers are only ever exposed transiently through
the candidate portal during each year's short answer-key objection
window, not a durable public archive), or the official domain's own
robots.txt disallows automated fetching (e.g. tnpsc.gov.in) and this
system always respects that rather than fetching around it. Every one of
those exams still works fully through the existing manual "paste a URL"
flow (POST /admin/papers) -- automatic import is strictly an added
convenience for exams where a real, verifiable source exists, never a
requirement.

Adding another exam later means writing one more small adapter class and
registering it in ADAPTERS below -- nothing else in the ingestion
pipeline changes.
"""
from app.services.exam_sources.base import ExamSourceAdapter, PaperSource, SourceUnavailableError
from app.services.exam_sources.jee_advanced import JEEAdvancedSource
from app.services.exam_sources.jee_main import JEEMainSource
from app.services.exam_sources.upsc import UPSCSource

# exam slug (app/models/exam.py -- Exam.slug) -> adapter instance.
# A slug with no entry here simply has no automatic-import option --
# the existing manual "paste a URL" flow (POST /admin/papers) remains
# the only path for it, exactly as the spec requires ("manual URL/upload
# can remain as fallback").
ADAPTERS: dict[str, ExamSourceAdapter] = {
    "jee-advanced": JEEAdvancedSource(),
    "jee": JEEMainSource(),
    "upsc": UPSCSource(),
}


def get_source_adapter(exam_slug: str) -> ExamSourceAdapter | None:
    return ADAPTERS.get(exam_slug)


__all__ = [
    "ExamSourceAdapter",
    "PaperSource",
    "SourceUnavailableError",
    "ADAPTERS",
    "get_source_adapter",
]
