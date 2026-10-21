"""Quick standalone check for the UPSC auto-import adapter -- no DB, no
FastAPI app, just the HTTP fetch + HTML parsing logic. Useful to verify
the Akamai/403 fix and see exactly what papers a given year resolves to
before running the real thing through the admin UI.

Usage:
    python -m scripts.test_upsc_adapter 2023
    python -m scripts.test_upsc_adapter 2024 2025 2026
"""
import asyncio
import selectors
import sys

from app.services.exam_sources.upsc import UPSCSource
from app.services.exam_sources.base import SourceUnavailableError


async def check_year(source: UPSCSource, year: int) -> None:
    print(f"\n=== UPSC {year} ===")
    try:
        papers = await source.find_papers(year)
    except SourceUnavailableError as exc:
        print(f"  SourceUnavailableError: {exc}")
        return

    if not papers:
        print("  No matching papers found (not published yet, outside the "
              "page's retained window, or the page structure changed).")
        return

    for p in papers:
        print(f"  - {p.title}")
        print(f"      subject : {p.exam_subject_slug}")
        print(f"      pdf_url : {p.pdf_url}")


async def main(years: list[int]) -> None:
    source = UPSCSource()
    for year in years:
        await check_year(source, year)


if __name__ == "__main__":
    years = [int(a) for a in sys.argv[1:]] or [2024, 2025]
    # Same Windows event-loop workaround as scripts/seed_exams.py -- not
    # strictly needed here (no DB/psycopg involved) but harmless and
    # keeps this script consistent with the others.
    asyncio.run(main(years), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
