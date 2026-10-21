"""Adapter contract for the Official Exam Source Resolver -- see this
package's __init__.py for the overall design rationale.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional

import httpx

logger = logging.getLogger(__name__)


class SourceUnavailableError(RuntimeError):
    """Raised when an adapter cannot even ask its official source whether
    a paper exists -- the source domain is unreachable, times out, or
    returns something that isn't a normal HTTP response (network error,
    DNS failure, 5xx from the exam's own server).

    Deliberately NOT raised just because a specific year/paper doesn't
    exist yet (e.g. asking for a year before that exam started, or a
    paper that hasn't been published yet this cycle) -- that is a normal,
    expected outcome and is represented by find_papers() simply returning
    an empty (or partial) list, not an error. This distinction matters to
    the caller (app/routers/paper_ingestion.py): "the official site is
    down, try again later" and "this paper genuinely doesn't exist" need
    different admin-facing messages.
    """


@dataclass
class PaperSource:
    """One candidate previous-year paper an adapter found on an exam's
    official website, with its existence already confirmed (see
    ExamSourceAdapter.find_papers's contract below) -- never an unverified
    guess at a URL.

    Deliberately a small, plain in-memory object -- NOT a duplicate of
    ExamPaperSource (app/models/paper_source.py). It carries only what
    the resolver actually knows and the existing ingestion pipeline
    actually needs to register a paper (see
    app/services/auto_import.py::register_resolved_paper, which maps one
    of these onto an ExamPaperSource the exact same way the manual
    "Register Paper" admin flow already does).
    """

    title: str
    year: int
    # Free-text label for which paper/sitting this is within the year,
    # e.g. "Paper 1", "Paper 2", "AAT" -- stored into
    # ExamPaperSource.shift on registration (see auto_import.py for why
    # that existing column, not a new one, is reused for this).
    paper_type: str
    pdf_url: str
    # The page this adapter found pdf_url listed on -- kept for the same
    # audit reason ExamPaperSource.source_url already exists (see that
    # model's own docstring): "where did this content come from".
    source_url: str
    answer_key_url: Optional[str] = None
    language: str = "English"
    # ExamSubject.slug (app/models/exam.py) this specific PDF belongs to,
    # when the adapter can tell -- e.g. a UPSC Prelims PDF is genuinely
    # one subject (General Studies vs CSAT), unlike a JEE Advanced
    # booklet which mixes Physics+Chemistry+Maths in one PDF and so
    # leaves this None (see auto_import.py::_register_one, which only
    # sets ExamPaperSource.exam_subject_id when this is provided and
    # resolves to a real ExamSubject row for the exam -- an unmatched or
    # omitted slug is never invented, it just registers with
    # exam_subject_id=None same as before this field existed).
    exam_subject_slug: Optional[str] = None


class ExamSourceAdapter(ABC):
    """One exam's official-source lookup logic.

    Implementations MUST hard-code their exam's real official domain --
    never construct a URL to search, and never fetch from a domain not
    explicitly named in the adapter's own source code. See this
    package's __init__.py for why ("VERY IMPORTANT -- DO NOT BUILD A
    UNIVERSAL SCRAPER" in the original spec).
    """

    #: app/models/exam.py Exam.slug this adapter resolves papers for.
    exam_slug: str

    @abstractmethod
    async def find_papers(self, year: int) -> List[PaperSource]:
        """Returns every paper this adapter could confirm exists for
        `year` on its exam's official site.

        Contract:
          - Every returned PaperSource's pdf_url has already been
            confirmed (via a real HTTP request against the official
            domain, not assumed) to resolve to an actual PDF -- see
            _confirm_pdf_url below, which every adapter should use for
            this rather than re-implementing the check.
          - A year with nothing published yet (too early, or simply not
            released) returns an empty list -- this is a normal, expected
            result, never an error.
          - Raises SourceUnavailableError only when the adapter's official
            source itself couldn't be reached at all (see that
            exception's own docstring) -- never for "this specific
            paper/year isn't there".
        """
        raise NotImplementedError

    async def _confirm_pdf_url(self, client: httpx.AsyncClient, url: str) -> bool:
        """True only if `url` resolves to a real, fetchable PDF -- a HEAD
        request first (cheap, no body download), falling back to a
        streamed GET that reads just enough of the response to check the
        PDF magic bytes if the server doesn't support/honor HEAD (some
        static file hosts return a misleading HEAD response, or block it
        entirely). Never trusts a URL just because it matches the
        adapter's known naming pattern -- a not-yet-published year/paper
        for a pattern that's otherwise correct must still come back
        False, not True.

        Raises nothing on a 404/expected "not there yet" -- that's a
        normal False return. Network-level failures (DNS, timeout,
        connection refused) propagate as SourceUnavailableError, since
        those mean the adapter can't evaluate this URL at all, which is a
        different situation from a confirmed 404.
        """
        try:
            resp = await client.head(url, follow_redirects=True, timeout=15.0)
            if resp.status_code == 200:
                content_type = (resp.headers.get("content-type") or "").lower()
                if "pdf" in content_type or content_type == "":
                    # Some static hosts omit/mis-set content-type on HEAD
                    # -- a 200 with no contradicting content-type is
                    # treated as a good sign, but see the GET fallback
                    # below for the actual byte-level confirmation on
                    # anything HEAD leaves ambiguous.
                    return True
                logger.info(
                    "PDF confirm HEAD %s -> 200 but content-type=%r (not pdf-like), "
                    "falling back to GET", url, content_type,
                )
            elif resp.status_code == 404:
                return False
            else:
                logger.info(
                    "PDF confirm HEAD %s -> unexpected status %s (final url after "
                    "redirects: %s), falling back to GET", url, resp.status_code, resp.url,
                )
        except httpx.HTTPError as exc:
            logger.info("HEAD check failed for %s (%s), falling back to GET", url, exc)

        try:
            async with client.stream("GET", url, follow_redirects=True, timeout=20.0) as resp:
                if resp.status_code == 404:
                    return False
                if resp.status_code != 200:
                    logger.info(
                        "PDF confirm GET %s -> status %s (final url after redirects: "
                        "%s), treating as not-a-pdf", url, resp.status_code, resp.url,
                    )
                    return False
                first_bytes = b""
                async for chunk in resp.aiter_bytes():
                    first_bytes += chunk
                    if len(first_bytes) >= 5:
                        break
                ok = first_bytes.startswith(b"%PDF-")
                if not ok:
                    logger.info(
                        "PDF confirm GET %s -> 200 (final url: %s) but body doesn't "
                        "start with %%PDF- (first bytes: %r)", url, resp.url, first_bytes,
                    )
                return ok
        except httpx.HTTPError as exc:
            raise SourceUnavailableError(
                f"Could not reach the official source to verify {url}: {exc}"
            ) from exc
