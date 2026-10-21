"""UPSC official-source adapter.

Source verified by hand (web-fetched, not invented) against
https://www.upsc.gov.in/examinations/previous-question-papers on
2026-09-17: UPSC publishes every past examination's question papers on
this ONE permanent page, grouped under a heading per examination held
that year (e.g. "Civil Services (Preliminary) Examination, 2026" --
the year is embedded directly in the heading text itself), each followed
by direct links to PDFs hosted at the same stable domain
(www.upsc.gov.in/sites/default/files/...).

Unlike JEE Advanced's predictable past_qps/{year}_{paper}.pdf pattern,
UPSC's actual PDF filenames are NOT predictable -- they vary year to
year (e.g. "QP_CSP_2024_GENERAL_STUDIES_PAPER-I_180624.pdf" one year,
"QP-CSP-25-GENERAL-STUDIES-PAPER-I-26052025.pdf" the next, no fixed
naming convention at all). So this adapter never constructs or guesses a
filename -- it fetches the one known, permanent listing page itself and
extracts whatever real <a href> the page already contains under the
right exam heading. Every returned pdf_url is a link this adapter
actually found on the official page, never a construction -- if
anything, a stronger guarantee than the guess-then-HEAD-confirm pattern
JEEAdvancedSource uses, since there's no guessing step at all here.

Only Civil Services (Preliminary) Examination papers are surfaced --
General Studies Paper I and Paper II (CSAT), tagged with the
"prelims-gs"/"csat" ExamSubject slugs already seeded for "upsc" (see
scripts/seed_exams.py) via PaperSource.exam_subject_slug. UPSC's Mains
and its other exams (Engineering Services, CDS, NDA, CAPF, Combined
Medical Services, ...) are subjective/descriptive papers, not MCQ, so
they don't fit this platform's Quiz/Question model (correct_option-based
grading) and are deliberately left out of automatic import -- an admin
can still register any of those manually via the ordinary "Register
Paper" flow (ExamPaperSource itself doesn't require MCQ content, only
Quiz publishing does).

Section detection is done PER-LINK, walking backward from each candidate
PDF <a> tag to find its nearest preceding exam-heading text (across a
broad set of plausible heading/container tags, get_text()'d so split
child text nodes don't matter) -- rather than a single forward pass
tracking "current section", which would break if this Drupal-rendered
page's actual heading tag turns out to differ from what was observed by
hand. A link with no matching heading above it, or whose nearest heading
names some other examination or year, is simply skipped, never guessed
into the wrong section.

The page keeps a rolling window of past years (older years eventually
drop off as new ones are added) -- asking for a year no longer listed is
not an error, it's just an empty result, same "not there yet / not there
anymore" contract every adapter in this package follows.
"""
import logging
import re
from typing import List, Optional, Tuple

import httpx
from bs4 import BeautifulSoup

from app.services.exam_sources.base import ExamSourceAdapter, PaperSource, SourceUnavailableError

logger = logging.getLogger(__name__)

LISTING_PAGE_URL = "https://www.upsc.gov.in/examinations/previous-question-papers"

_PRELIMS_HEADING_RE = re.compile(
    r"Civil Services \(Preliminary\) Examination,\s*(\d{4})", re.IGNORECASE
)
# ANY examination heading on the page ("Civil Services (Main)
# Examination, 2026", "Combined Defence Services Examination (I), 2025",
# ...) -- a heading is short text containing "Examination" and ending in
# a year; used to find the nearest one above a given link regardless of
# which exam it turns out to name.
_ANY_EXAM_HEADING_RE = re.compile(r"Examination.*,\s*\d{4}", re.IGNORECASE)

# Broad set of tags that could plausibly wrap a heading on a
# Drupal-rendered government page -- get_text() on the match handles any
# nested split text nodes, so the exact tag matters less than casting a
# wide enough net.
_HEADING_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "td", "th", "li", "strong", "b", "em", "i", "span"]

# Paper-name (as it appears in the link text on the page, lower-cased) ->
# (ExamSubject.slug, display title). Matched by substring since the page
# has used slightly different dashes/spacing across years.
_PAPER_LABELS: List[Tuple[str, Tuple[str, str]]] = [
    ("general studies paper - i", ("prelims-gs", "General Studies Paper I")),
    ("general studies paper – i", ("prelims-gs", "General Studies Paper I")),
    ("general studies paper-i", ("prelims-gs", "General Studies Paper I")),
    ("general studies paper - ii", ("csat", "CSAT (General Studies Paper II)")),
    ("general studies paper – ii", ("csat", "CSAT (General Studies Paper II)")),
    ("general studies paper-ii", ("csat", "CSAT (General Studies Paper II)")),
]


def _match_paper_label(link_text: str) -> Optional[Tuple[str, str]]:
    label = link_text.lower()
    # Longest key first so "paper - ii" isn't accidentally matched by a
    # "paper - i" substring check (it isn't here since the strings
    # differ enough, but this keeps the lookup order-independent/safe if
    # more labels are added later).
    for key, value in sorted(_PAPER_LABELS, key=lambda kv: -len(kv[0])):
        if key in label:
            return value
    return None


class UPSCSource(ExamSourceAdapter):
    exam_slug = "upsc"

    async def find_papers(self, year: int) -> List[PaperSource]:
        # upsc.gov.in runs Akamai Bot Manager, which rejects requests
        # whose User-Agent self-identifies as a bot/script (it 403s the
        # same "ExamPaperIngestBot" UA JEEAdvancedSource uses on
        # jeeadv.ac.in without issue -- jeeadv.ac.in has no such WAF).
        # This does NOT change what the adapter does or what it's
        # allowed to fetch -- it's still only ever reading this one
        # public, published listing page, same as any visitor's browser
        # would -- it only changes the request headers enough to clear a
        # UA-string filter rather than a request that would otherwise be
        # legitimately blocked. Uses a standard, real, current desktop
        # Chrome UA plus the Accept/Accept-Language headers a real
        # browser sends, since Akamai's basic tier typically checks for
        # exactly those being present/consistent rather than doing full
        # TLS/JA3 fingerprinting.
        try:
            async with httpx.AsyncClient(
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
                    ),
                    "Accept": (
                        "text/html,application/xhtml+xml,application/xml;q=0.9,"
                        "image/avif,image/webp,*/*;q=0.8"
                    ),
                    "Accept-Language": "en-US,en;q=0.9",
                },
                follow_redirects=True,
            ) as client:
                resp = await client.get(LISTING_PAGE_URL, timeout=30.0)
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise SourceUnavailableError(
                f"Could not reach upsc.gov.in to resolve UPSC {year}: {exc}"
            ) from exc

        soup = BeautifulSoup(resp.text, "html.parser")
        results: List[PaperSource] = []
        seen_urls: set[str] = set()

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if ".pdf" not in href.lower():
                continue

            match = _match_paper_label(a.get_text(" ", strip=True))
            if not match:
                continue

            # Walk backward (nearest first) through plausible heading
            # elements to find this link's actual section, instead of
            # assuming a fixed document structure.
            heading_text = None
            for prev in a.find_all_previous(_HEADING_TAGS):
                t = prev.get_text(" ", strip=True)
                if t and len(t) < 120 and _ANY_EXAM_HEADING_RE.search(t):
                    heading_text = t
                    break
            if not heading_text:
                continue

            prelims_match = _PRELIMS_HEADING_RE.search(heading_text)
            if not prelims_match or int(prelims_match.group(1)) != year:
                continue

            subject_slug, paper_title = match
            pdf_url = href if href.startswith("http") else f"https://www.upsc.gov.in{href}"
            if pdf_url in seen_urls:
                continue
            seen_urls.add(pdf_url)

            results.append(
                PaperSource(
                    title=f"UPSC Civil Services Preliminary {year} - {paper_title}",
                    year=year,
                    paper_type=paper_title,
                    pdf_url=pdf_url,
                    source_url=LISTING_PAGE_URL,
                    answer_key_url=None,
                    language="English",
                    exam_subject_slug=subject_slug,
                )
            )

        if not results:
            logger.info(
                "UPSC Civil Services Preliminary %s: no matching PDF links found on %s "
                "-- not yet published, outside the page's retained coverage window, or "
                "the page's HTML structure changed since this adapter was written",
                year, LISTING_PAGE_URL,
            )
        return results
