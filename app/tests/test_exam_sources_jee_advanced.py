"""Tests for app/services/exam_sources/jee_advanced.py -- the only
registered Official Source Resolver adapter today.

No live network call: ExamSourceAdapter._confirm_pdf_url (base.py) is
the one place that would ever touch the network, so it's patched at the
instance level here -- these tests exercise the adapter's own logic
(which URLs it builds, for which years, and how it reacts to
found/not-found/unreachable) independently of whether jeeadv.ac.in is
actually reachable right now. Same "mock the boundary, not the logic"
convention as tests/test_paper_extraction.py and
tests/test_paper_persistence.py.
"""
import unittest
from unittest.mock import AsyncMock, patch

from app.services.exam_sources.base import SourceUnavailableError
from app.services.exam_sources.jee_advanced import JEEAdvancedSource


class CandidateUrlTests(unittest.TestCase):
    """The exact URL pattern verified by hand against the live
    jeeadv.ac.in/archive.html page -- see jee_advanced.py's module
    docstring for the source of truth this was copied from."""

    def setUp(self):
        self.adapter = JEEAdvancedSource()

    def test_pre_2019_has_no_language_suffix(self):
        self.assertEqual(
            self.adapter._candidate_url(2018, 1),
            "https://jeeadv.ac.in/past_qps/2018_1.pdf",
        )
        self.assertEqual(
            self.adapter._candidate_url(2018, 2),
            "https://jeeadv.ac.in/past_qps/2018_2.pdf",
        )

    def test_2019_and_later_has_english_suffix(self):
        self.assertEqual(
            self.adapter._candidate_url(2019, 1),
            "https://jeeadv.ac.in/past_qps/2019_1_English.pdf",
        )
        self.assertEqual(
            self.adapter._candidate_url(2025, 2),
            "https://jeeadv.ac.in/past_qps/2025_2_English.pdf",
        )


class FindPapersTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.adapter = JEEAdvancedSource()

    async def test_returns_both_papers_when_both_confirmed(self):
        with patch.object(JEEAdvancedSource, "_confirm_pdf_url", AsyncMock(return_value=True)):
            papers = await self.adapter.find_papers(2024)

        self.assertEqual(len(papers), 2)
        self.assertEqual(papers[0].paper_type, "Paper 1")
        self.assertEqual(papers[1].paper_type, "Paper 2")
        self.assertEqual(papers[0].pdf_url, "https://jeeadv.ac.in/past_qps/2024_1_English.pdf")
        self.assertEqual(papers[0].year, 2024)
        self.assertIsNone(papers[0].answer_key_url)  # never guessed -- see module docstring
        self.assertEqual(papers[0].source_url, "https://jeeadv.ac.in/archive.html")

    async def test_returns_only_the_paper_that_was_confirmed(self):
        """A year where only Paper 1 has been published yet (e.g. the
        exam just happened and Paper 2 isn't up) must not invent Paper 2
        -- confirmed=False for its URL means it's simply omitted."""

        async def fake_confirm(client, url):
            return "_1_" in url

        with patch.object(JEEAdvancedSource, "_confirm_pdf_url", fake_confirm):
            papers = await self.adapter.find_papers(2027)

        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0].paper_type, "Paper 1")

    async def test_returns_empty_list_when_nothing_confirmed(self):
        """Not-yet-published is a normal empty result, never an error."""
        with patch.object(JEEAdvancedSource, "_confirm_pdf_url", AsyncMock(return_value=False)):
            papers = await self.adapter.find_papers(2099)
        self.assertEqual(papers, [])

    async def test_years_before_2007_return_empty_without_any_network_call(self):
        mock_confirm = AsyncMock(return_value=True)
        with patch.object(JEEAdvancedSource, "_confirm_pdf_url", mock_confirm):
            papers = await self.adapter.find_papers(1999)
        self.assertEqual(papers, [])
        mock_confirm.assert_not_awaited()

    async def test_source_unavailable_propagates(self):
        """A genuine network failure while checking the official source
        must surface as SourceUnavailableError, not silently as 'no
        papers found' -- the caller (app/services/auto_import.py) treats
        those two situations very differently."""
        with patch.object(
            JEEAdvancedSource, "_confirm_pdf_url",
            AsyncMock(side_effect=SourceUnavailableError("jeeadv.ac.in unreachable")),
        ):
            with self.assertRaises(SourceUnavailableError):
                await self.adapter.find_papers(2024)


if __name__ == "__main__":
    unittest.main()
