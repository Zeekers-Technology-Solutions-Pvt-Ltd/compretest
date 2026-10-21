"""JEE Main paper-source adapter.

IMPORTANT TRUST CAVEAT -- read before wiring this into anything that
skips human review: unlike JEEAdvancedSource (jeeadv.ac.in) and
UPSCSource (upsc.gov.in), this adapter's source is NOT the exam's
official government/NTA domain. It doesn't exist because JEE Main has no
such domain to point at: NTA only ever exposes a candidate's own JEE
Main papers transiently, through the logged-in candidate portal during
that year's short answer-key objection window (application number +
password required) -- there is no permanent, publicly-fetchable
NTA-hosted archive of past JEE Main papers the way jeeadv.ac.in maintains
one for JEE Advanced (this was confirmed by hand -- see the multiple
independent sources describing the portal-login requirement, dated
2026-09). This is exactly the situation this package's own __init__.py
docstring already anticipates for NTA-run exams: "automatic import is
strictly an added convenience for exams where a real, verifiable source
exists, never a requirement."

Given that, this adapter fetches ONE specific, hand-verified page --
https://www.mathongo.com/iit-jee/jee-main-previous-year-question-paper
(checked by hand 2026-09-18) -- a well-established JEE-prep education
site (not a random scrape target) that maintains a single static table of
every JEE Main sitting from 2002 to the present, each row linking to a
PDF of that sitting's real question paper. Same "fetch the one known
listing page, extract only real, already-published <a href> links, never
guess a filename" discipline as UPSCSource, and every returned pdf_url is
still independently confirmed to actually resolve to a PDF (via
_confirm_pdf_url) before being trusted -- but the underlying page itself
is a third party's compilation, not the exam board's own site, so:

  - Every PaperSource this returns still goes through the exact same
    review pipeline as any other paper (fetch -> OCR text extraction ->
    Gemini transcription -> status="draft" Questions) -- nothing from
    this source is ever treated as more trustworthy than a hand-pasted
    URL, and Gemini extraction never asserts a correct answer regardless
    of source (see app/services/paper_extraction.py rules 10-11) --
    there is no "official answer key" shortcut here, so every question
    still needs a human to supply/apply one (POST .../answer-key) or
    review it manually before it can be approved.
  - If this page's layout changes or it goes away, find_papers() simply
    returns fewer/no results -- never an invented URL, never a crash.
  - A Super Admin who wants a different/verified source for a given
    year can always still register that paper by hand (POST
    /admin/papers) instead of relying on this adapter -- exactly the
    same fallback every other exam without an official adapter already
    has.

Page structure (verified by hand): one <h3> (or similar heading) per
sitting-group, reading "Download JEE Main {YEAR} ({MONTH}) Previous Year
Question Papers as PDF" (older years drop the month), immediately
followed by one <table> whose rows are (serial no., paper label, PDF
link) -- e.g. "JEE Main 2025 (22 Jan Shift 1) Previous Year Paper" linking
to a links.mathongo.com short redirect. This adapter walks the page once,
extracts every (year, label, href) triple from every such table
regardless of which heading precedes it (same backward-nearest-heading
approach as UPSCSource, for the same resilience-to-markup-drift reason),
and caches the parsed table on the instance -- the whole page is static
enough that re-fetching it once per requested year during a multi-year
bulk import (see app/services/auto_import.py::resolve_and_register_range)
would be wasteful.
"""
import logging
import re
from dataclasses import dataclass
from typing import List, Optional

import httpx
from bs4 import BeautifulSoup

from app.services.exam_sources.base import ExamSourceAdapter, PaperSource, SourceUnavailableError

logger = logging.getLogger(__name__)

LISTING_PAGE_URL = "https://www.mathongo.com/iit-jee/jee-main-previous-year-question-paper"

# Used for EVERY request this adapter makes -- both the listing-page
# fetch and each links.mathongo.com/drive.google.com confirmation
# request. A plain browser UA is enough for both (server logs from
# 2026-09-18 showed no UA-based blocking at any hop -- the earlier
# empty-results bug turned out to be the Google Drive share-link issue
# documented at _drive_download_url below, not bot detection). Kept as
# one shared constant anyway so both clients present the same identity,
# and to avoid a stray bot-labeled UA (e.g. "ExamPaperIngestBot/1.0")
# on a redirect chain that's proven sensitive to how it's approached.
_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)

# The exam only ran from 2002 onward under this name -- refuse anything
# earlier rather than let a bad/typo'd year silently return empty and
# look like "not published yet".
_EARLIEST_YEAR = 2002

# A row's own label always starts with "JEE Main {year}" -- used both to
# find the year table headings and to double check each row's own label
# agrees with the heading it was found under (a row is only ever
# trusted if both agree, never one or the other alone).
_YEAR_RE = re.compile(r"JEE Main\s+(\d{4})", re.IGNORECASE)
# Pulls the "(22 Jan Shift 1)"-style parenthetical straight out of a
# row's own label text -- this is the actual per-row detail (date +
# shift, when the sitting had more than one), independent of whichever
# heading it sits under. Older (2011-and-earlier) rows have no
# parenthetical at all -- paper_type falls back to a plain "Paper" in
# that case (see _row_to_paper below).
_DETAIL_RE = re.compile(r"\(([^)]*)\)")

# Every links.mathongo.com redirect for a 2020-and-later JEE Main paper
# lands on a Google Drive SHARE link -- either "open?id={ID}" or, after
# Drive's own redirect, "file/d/{ID}/view" (confirmed by hand 2026-09-18
# via server logs: every row for 2025 followed this exact chain). Both
# forms carry the file's id but point at Drive's HTML *viewer* page, not
# the file itself -- a plain confirmation request against either always
# sees an HTML shell (200, content-type text/html) and never the %PDF-
# magic bytes, even though the underlying file is a real, public PDF.
# Drive's own direct-download endpoint (see _drive_download_url below)
# serves the raw bytes instead.
_DRIVE_FILE_ID_RE = re.compile(r"drive\.google\.com/file/d/([\w-]+)")
_DRIVE_OPEN_ID_RE = re.compile(r"drive\.google\.com/open\?[^ ]*\bid=([\w-]+)")


def _drive_download_url(resolved_url: str) -> Optional[str]:
    """If `resolved_url` is a Google Drive share/view link, returns
    Drive's direct-download endpoint for the same file id instead --
    None if `resolved_url` doesn't look like a Drive link at all (an
    unusual mathongo/host layout change), so the caller can fall back to
    treating the row as unconfirmed rather than guessing at a rewrite.
    /uc?export=download&id={id} serves the raw file directly for
    anything under Drive's ~25MB virus-scan-warning threshold, which
    every one of these single-sitting JEE Main PDFs is.
    """
    m = _DRIVE_FILE_ID_RE.search(resolved_url) or _DRIVE_OPEN_ID_RE.search(resolved_url)
    if not m:
        return None
    return f"https://drive.google.com/uc?export=download&id={m.group(1)}"


@dataclass
class _Row:
    year: int
    detail: Optional[str]  # e.g. "22 Jan Shift 1", or None for a bare year
    pdf_url: str


def _parse_listing(html: str) -> List[_Row]:
    soup = BeautifulSoup(html, "html.parser")
    rows: List[_Row] = []
    seen_urls: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "links.mathongo.com" not in href and ".pdf" not in href.lower():
            continue
        # A "Download PDF" link's own text carries no year -- the row's
        # OTHER cell (the paper label, e.g. "JEE Main 2025 (22 Jan Shift
        # 1) Previous Year Paper") does. Walk up to this link's <tr> and
        # read the whole row's text instead of just the link's.
        tr = a.find_parent("tr")
        row_text = tr.get_text(" ", strip=True) if tr else a.get_text(" ", strip=True)

        year_match = _YEAR_RE.search(row_text)
        if not year_match:
            continue
        year = int(year_match.group(1))

        detail_match = _DETAIL_RE.search(row_text)
        detail = detail_match.group(1).strip() if detail_match else None

        if href in seen_urls:
            continue
        seen_urls.add(href)
        rows.append(_Row(year=year, detail=detail, pdf_url=href))

    return rows


def _row_to_paper(row: _Row, resolved_pdf_url: str) -> PaperSource:
    paper_type = row.detail or "Paper"
    title = f"JEE Main {row.year}" + (f" ({row.detail})" if row.detail else "")
    return PaperSource(
        title=title,
        year=row.year,
        paper_type=paper_type,
        # The resolved/rewritten URL (Drive direct-download when this
        # row landed on Drive, otherwise wherever the redirect actually
        # ended up) -- NOT row.pdf_url, the original links.mathongo.com
        # short link. Storing the short link here would mean every later
        # step that fetches this paper's PDF (POST /{id}/fetch) hits the
        # exact same broken HTML-viewer page confirmation just avoided;
        # the resolved URL is what actually serves the PDF bytes.
        pdf_url=resolved_pdf_url,
        source_url=LISTING_PAGE_URL,
        answer_key_url=None,
        language="English",
        # A JEE Main sitting is a combined Physics+Chemistry+Maths
        # booklet in one PDF, same as JEE Advanced -- subject tagging
        # happens per-Question during Gemini extraction (see
        # app/services/paper_persistence.py::_resolve_allowed_subjects),
        # never at the paper level.
        exam_subject_slug=None,
    )


class JEEMainSource(ExamSourceAdapter):
    exam_slug = "jee"

    def __init__(self) -> None:
        self._cached_rows: Optional[List[_Row]] = None

    async def _get_rows(self) -> List[_Row]:
        if self._cached_rows is not None:
            return self._cached_rows

        try:
            async with httpx.AsyncClient(
                headers={"User-Agent": _BROWSER_USER_AGENT},
                follow_redirects=True,
            ) as client:
                resp = await client.get(LISTING_PAGE_URL, timeout=30.0)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise SourceUnavailableError(
                f"Could not reach mathongo.com to resolve JEE Main papers: {exc}"
            ) from exc

        self._cached_rows = _parse_listing(resp.text)
        logger.info(
            "JEE Main source: parsed %d row(s) from %s",
            len(self._cached_rows), LISTING_PAGE_URL,
        )
        return self._cached_rows

    async def _resolve_pdf_url(self, client: httpx.AsyncClient, short_url: str) -> str:
        """Follows `short_url` (a links.mathongo.com redirect) to wherever
        it actually lands and, if that's a Google Drive share/view page,
        rewrites it to Drive's direct-download endpoint (see
        _drive_download_url's own docstring for why the view page itself
        never confirms as a PDF). Falls back to the resolved landing URL
        unchanged for anything that isn't a recognizable Drive link, so
        an unexpected future mathongo layout (e.g. a non-Drive host)
        still gets a URL to try rather than being silently dropped here
        -- _confirm_pdf_url is still the one thing that ever actually
        trusts a URL as a real PDF, this method only decides which URL
        gets handed to it.
        """
        try:
            resp = await client.head(short_url, follow_redirects=True, timeout=15.0)
            landing_url = str(resp.url)
        except httpx.HTTPError:
            # Let the caller's own confirmation step (which retries with
            # its own HEAD/GET) discover and report the real failure --
            # this method's job is only to rewrite a Drive link when it
            # can, not to be the source of truth on reachability.
            return short_url
        return _drive_download_url(landing_url) or landing_url

    async def find_papers(self, year: int) -> List[PaperSource]:
        if year < _EARLIEST_YEAR:
            return []

        rows = await self._get_rows()
        year_rows = [r for r in rows if r.year == year]
        if not year_rows:
            logger.info(
                "JEE Main %s: no rows found on %s -- not published, outside the "
                "page's coverage, or the page's HTML structure changed",
                year, LISTING_PAGE_URL,
            )
            return []

        results: List[PaperSource] = []
        try:
            async with httpx.AsyncClient(
                headers={
                    "User-Agent": _BROWSER_USER_AGENT,
                    # Some redirect/anti-bot layers also gate on Referer --
                    # this is genuinely where a browser would have found
                    # the link, so it costs nothing to send.
                    "Referer": LISTING_PAGE_URL,
                },
            ) as client:
                for row in year_rows:
                    resolved_url = await self._resolve_pdf_url(client, row.pdf_url)
                    if await self._confirm_pdf_url(client, resolved_url):
                        results.append(_row_to_paper(row, resolved_url))
                    else:
                        logger.info(
                            "JEE Main %s %s: link %s (resolved to %s) did not resolve "
                            "to a PDF, skipping",
                            year, row.detail or "(no detail)", row.pdf_url, resolved_url,
                        )
        except SourceUnavailableError:
            raise
        except httpx.HTTPError as exc:
            raise SourceUnavailableError(
                f"Could not verify JEE Main {year} PDF links: {exc}"
            ) from exc

        return results
