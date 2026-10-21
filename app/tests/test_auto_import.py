"""Tests for app/services/auto_import.py -- the glue between the Official
Source Resolver (app/services/exam_sources/) and the EXISTING paper
ingestion pipeline (fetch_and_extract / persist_parsed_paper).

Same "mock the boundary, not the logic" convention as
tests/test_paper_persistence.py and tests/test_paper_ingestion_router.py:
no live database, no live network. resolve_and_register is tested
against a mocked AsyncSession; run_auto_import_job is tested against a
fake AsyncSessionLocal context manager wrapping the same kind of mocked
session, with fetch_and_extract/persist_parsed_paper themselves patched
out (those are exercised by their own test files).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.auto_import import (
    AutoImportError,
    _register_one,
    resolve_and_register,
    run_auto_import_job,
)
from app.services.exam_sources import PaperSource, SourceUnavailableError
from app.services.paper_ingestion import PdfFetchError
from app.services.paper_parser import PaperParserError


def _fake_exam(**overrides):
    defaults = dict(id=9, slug="jee-advanced", name="JEE Advanced")
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _fake_user(**overrides):
    defaults = dict(id=3, organization_id=None)
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _fake_source(**overrides):
    defaults = dict(
        title="JEE Advanced 2024 Paper 1",
        year=2024,
        paper_type="Paper 1",
        pdf_url="https://jeeadv.ac.in/past_qps/2024_1_English.pdf",
        source_url="https://jeeadv.ac.in/archive.html",
        answer_key_url=None,
        language="English",
    )
    defaults.update(overrides)
    return PaperSource(**defaults)


def _mock_db(existing=None):
    db = AsyncMock()
    db.execute = AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: existing))
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


class RegisterOneTests(unittest.IsolatedAsyncioTestCase):
    async def test_creates_a_new_paper_with_expected_fields(self):
        db = _mock_db(existing=None)
        exam = _fake_exam()
        source = _fake_source()

        paper = await _register_one(db, exam=exam, source=source, current_user=_fake_user())

        db.add.assert_called_once()
        added = db.add.call_args[0][0]
        self.assertIs(added, paper)
        self.assertEqual(paper.exam_id, exam.id)
        self.assertEqual(paper.year, 2024)
        # paper_type is carried via the existing `shift` column, not a
        # new one -- see auto_import.py's own comment on this reuse.
        self.assertEqual(paper.shift, "Paper 1")
        self.assertEqual(paper.source_url, source.pdf_url)
        self.assertEqual(paper.answer_key_url, None)
        self.assertEqual(paper.status, "discovered")
        db.flush.assert_awaited_once()

    async def test_reuses_an_already_registered_paper_instead_of_duplicating(self):
        existing_paper = SimpleNamespace(id=555, status="parsed")
        db = _mock_db(existing=existing_paper)

        result = await _register_one(db, exam=_fake_exam(), source=_fake_source(), current_user=_fake_user())

        self.assertIs(result, existing_paper)
        db.add.assert_not_called()


class ResolveAndRegisterTests(unittest.IsolatedAsyncioTestCase):
    async def test_raises_when_exam_has_no_adapter(self):
        db = _mock_db()
        with patch("app.services.auto_import.get_source_adapter", return_value=None):
            with self.assertRaises(AutoImportError):
                await resolve_and_register(db, exam=_fake_exam(slug="neet"), year=2024, current_user=_fake_user())

    async def test_wraps_source_unavailable_as_auto_import_error(self):
        db = _mock_db()
        fake_adapter = SimpleNamespace(find_papers=AsyncMock(side_effect=SourceUnavailableError("down")))
        with patch("app.services.auto_import.get_source_adapter", return_value=fake_adapter):
            with self.assertRaises(AutoImportError):
                await resolve_and_register(db, exam=_fake_exam(), year=2024, current_user=_fake_user())

    async def test_returns_empty_list_when_nothing_found_not_an_error(self):
        db = _mock_db()
        fake_adapter = SimpleNamespace(find_papers=AsyncMock(return_value=[]))
        with patch("app.services.auto_import.get_source_adapter", return_value=fake_adapter):
            papers = await resolve_and_register(db, exam=_fake_exam(), year=2099, current_user=_fake_user())
        self.assertEqual(papers, [])
        db.commit.assert_awaited_once()

    async def test_registers_and_commits_every_resolved_paper(self):
        db = _mock_db(existing=None)
        sources = [_fake_source(paper_type="Paper 1"), _fake_source(paper_type="Paper 2", pdf_url="https://jeeadv.ac.in/past_qps/2024_2_English.pdf")]
        fake_adapter = SimpleNamespace(find_papers=AsyncMock(return_value=sources))
        with patch("app.services.auto_import.get_source_adapter", return_value=fake_adapter):
            papers = await resolve_and_register(db, exam=_fake_exam(), year=2024, current_user=_fake_user())

        self.assertEqual(len(papers), 2)
        self.assertEqual(db.add.call_count, 2)
        db.commit.assert_awaited_once()


class _FakeSessionContextManager:
    """Stands in for AsyncSessionLocal() -- `async with AsyncSessionLocal()
    as db:` -- so run_auto_import_job's self-contained session can be
    swapped for a mocked one without a real database."""

    def __init__(self, db):
        self._db = db

    async def __aenter__(self):
        return self._db

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _fake_paper(**overrides):
    defaults = dict(id=42, status="discovered", error_message=None)
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class RunAutoImportJobTests(unittest.IsolatedAsyncioTestCase):
    def _patched_session(self, db):
        return patch("app.services.auto_import.AsyncSessionLocal", lambda: _FakeSessionContextManager(db))

    async def test_paper_no_longer_existing_is_a_silent_no_op(self):
        db = AsyncMock()
        db.get = AsyncMock(return_value=None)
        with self._patched_session(db):
            await run_auto_import_job(42)  # must not raise
        db.commit.assert_not_awaited()

    async def test_pdf_fetch_error_marks_paper_failed_and_stops(self):
        paper = _fake_paper()
        db = AsyncMock()
        db.get = AsyncMock(return_value=paper)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        with self._patched_session(db), \
             patch("app.services.auto_import.fetch_and_extract", AsyncMock(side_effect=PdfFetchError("404"))), \
             patch("app.services.auto_import.persist_parsed_paper", AsyncMock()) as mock_persist:
            await run_auto_import_job(paper.id)

        self.assertEqual(paper.status, "failed")
        self.assertIn("404", paper.error_message)
        mock_persist.assert_not_awaited()

    async def test_stops_after_fetch_if_paper_not_left_in_fetched_state(self):
        """fetch_and_extract already records its own specific failure
        (e.g. no extractable text) on the paper -- this job must not
        proceed to parse just because fetch_and_extract itself didn't
        raise."""
        paper = _fake_paper()

        async def fake_fetch(p):
            p.status = "failed"
            p.error_message = "No extractable text found"
            return []

        db = AsyncMock()
        db.get = AsyncMock(return_value=paper)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        with self._patched_session(db), \
             patch("app.services.auto_import.fetch_and_extract", AsyncMock(side_effect=fake_fetch)), \
             patch("app.services.auto_import.persist_parsed_paper", AsyncMock()) as mock_persist:
            await run_auto_import_job(paper.id)

        mock_persist.assert_not_awaited()

    async def test_happy_path_calls_persist_with_no_allowed_chapters(self):
        paper = _fake_paper()

        async def fake_fetch(p):
            p.status = "fetched"
            return []

        db = AsyncMock()
        db.get = AsyncMock(return_value=paper)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        with self._patched_session(db), \
             patch("app.services.auto_import.fetch_and_extract", AsyncMock(side_effect=fake_fetch)), \
             patch("app.services.auto_import.persist_parsed_paper", AsyncMock()) as mock_persist:
            await run_auto_import_job(paper.id)

        mock_persist.assert_awaited_once_with(db, paper.id, allowed_chapters=None, force_page_images=False)

    async def test_parser_error_marks_paper_failed(self):
        paper = _fake_paper()

        async def fake_fetch(p):
            p.status = "fetched"
            return []

        db = AsyncMock()
        db.get = AsyncMock(return_value=paper)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        with self._patched_session(db), \
             patch("app.services.auto_import.fetch_and_extract", AsyncMock(side_effect=fake_fetch)), \
             patch("app.services.auto_import.persist_parsed_paper", AsyncMock(side_effect=PaperParserError("bad chunk"))):
            await run_auto_import_job(paper.id)

        self.assertEqual(paper.status, "failed")
        self.assertIn("bad chunk", paper.error_message)


if __name__ == "__main__":
    unittest.main()
