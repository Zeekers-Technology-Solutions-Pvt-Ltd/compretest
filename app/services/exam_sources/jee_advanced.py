"""JEE Advanced official-source adapter.

Source verified by hand (web-fetched, not invented) against
https://jeeadv.ac.in/archive.html on 2026-09-17, which lists every past
paper under "Past Question Papers -> JEE (Advanced) Question Papers" as
direct links following one of two naming patterns:

    2007-2018:  https://jeeadv.ac.in/past_qps/{year}_{1|2}.pdf
    2019+:      https://jeeadv.ac.in/past_qps/{year}_{1|2}_English.pdf
                (a parallel _Hindi.pdf also exists from 2019+ -- not
                fetched here; English is the platform's working language
                and Gemini extraction rule 15 in paper_extraction.py
                assumes English source text)

Official answer keys are NOT included: jeeadv.ac.in only ever exposes the
provisional/final answer key through a time-limited link inside the
logged-in candidate portal during that year's short objection window --
there is no stable, permanently-archived answer-key URL analogous to
past_qps/ for question papers. Returning a guessed answer-key URL here
would violate the "never invent a URL" rule just as much as guessing a
question-paper URL would, so answer_key_url is always None; a Super
Admin who has one can still attach it via the existing manual "Apply
Answer Key" flow.

AAT (Architecture Aptitude Test) papers exist on the same archive page
but are a separate, optional exam for B.Arch admission -- out of scope
for this first adapter (JEE Advanced main papers only, per the "start
with ONE exam" instruction); a follow-up adapter/paper_type can add them
without touching this class.
"""
import logging
from typing import List

import httpx

from app.services.exam_sources.base import ExamSourceAdapter, PaperSource, SourceUnavailableError

logger = logging.getLogger(__name__)

ARCHIVE_PAGE_URL = "https://jeeadv.ac.in/archive.html"

# The archive switches naming convention starting 2019 (adds an explicit
# language suffix, since a parallel Hindi paper was introduced that
# year) -- see this module's docstring for both confirmed patterns.
_LANGUAGE_SUFFIX_FROM_YEAR = 2019

# The site has no papers before 2007 (JEE Advanced itself -- under that
# name -- did not exist before then); refuse anything earlier rather
# than construct a pattern-matching URL for a year that was never
# published under this scheme.
_EARLIEST_YEAR = 2007


class JEEAdvancedSource(ExamSourceAdapter):
    exam_slug = "jee-advanced"

    def _candidate_url(self, year: int, paper_number: int) -> str:
        if year >= _LANGUAGE_SUFFIX_FROM_YEAR:
            return f"https://jeeadv.ac.in/past_qps/{year}_{paper_number}_English.pdf"
        return f"https://jeeadv.ac.in/past_qps/{year}_{paper_number}.pdf"

    async def find_papers(self, year: int) -> List[PaperSource]:
        if year < _EARLIEST_YEAR:
            # Not an error -- this adapter's official source simply has
            # nothing that old; same "empty result, not a failure"
            # contract as a not-yet-published future year.
            return []

        results: List[PaperSource] = []
        try:
            async with httpx.AsyncClient(
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (compatible; ExamPaperIngestBot/1.0; "
                        "+admin-initiated previous-year-paper import)"
                    ),
                },
            ) as client:
                for paper_number in (1, 2):
                    url = self._candidate_url(year, paper_number)
                    if await self._confirm_pdf_url(client, url):
                        results.append(
                            PaperSource(
                                title=f"JEE Advanced {year} Paper {paper_number}",
                                year=year,
                                paper_type=f"Paper {paper_number}",
                                pdf_url=url,
                                source_url=ARCHIVE_PAGE_URL,
                                answer_key_url=None,
                                language="English",
                            )
                        )
                    else:
                        logger.info(
                            "JEE Advanced %s Paper %d not found at %s -- "
                            "skipping (not yet published, or outside the "
                            "archive's coverage)",
                            year, paper_number, url,
                        )
        except SourceUnavailableError:
            raise
        except httpx.HTTPError as exc:
            raise SourceUnavailableError(
                f"Could not reach jeeadv.ac.in to resolve JEE Advanced {year}: {exc}"
            ) from exc

        return results
