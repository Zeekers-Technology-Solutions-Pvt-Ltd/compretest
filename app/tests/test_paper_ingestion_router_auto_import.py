"""API tests for the auto-import endpoints added to
app/routers/paper_ingestion.py:
    GET  /admin/papers/auto-import/sources
    POST /admin/papers/auto-import

Same boundary-mocking convention as tests/test_paper_ingestion_router.py
-- `get_db` is overridden with a mock AsyncSession, and the service
layer (resolve_and_register / run_auto_import_job -- both already
covered by tests/test_auto_import.py) is patched out so this file only
exercises the route's own logic: auth wiring, exam lookup, status-code
mapping, and the response shape.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.security import get_super_admin_user
from app.database import get_db
from app.main import app
from app.services.auto_import import AutoImportError


def _fake_super_admin(**overrides):
    defaults = dict(id=1, role="super_admin", organization_id=None, is_admin=True)
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _fake_exam(**overrides):
    defaults = dict(id=9, slug="jee-advanced", name="JEE Advanced")
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _fake_registered_paper(**overrides):
    defaults = dict(
        id=101,
        exam_id=9,
        exam_subject_id=None,
        year=2024,
        shift="Paper 1",
        title="JEE Advanced 2024 Paper 1",
        source_url="https://jeeadv.ac.in/past_qps/2024_1_English.pdf",
        source_domain="jeeadv.ac.in",
        answer_key_url=None,
        status="discovered",
        error_message=None,
        fetched_at=None,
        parsed_at=None,
        created_at="2026-09-17T00:00:00",
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class ListAutoImportSourcesTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(app.dependency_overrides.clear)

    def test_returns_exams_that_have_a_registered_adapter(self):
        db = AsyncMock()
        exam = _fake_exam()
        db.execute = AsyncMock(return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [exam])))
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_super_admin_user] = lambda: _fake_super_admin()

        response = self.client.get("/admin/papers/auto-import/sources")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(body[0]["exam_slug"], "jee-advanced")
        self.assertEqual(body[0]["exam_id"], 9)

    def test_requires_super_admin_auth(self):
        """No dependency override at all -- the real get_current_user
        dependency underneath get_super_admin_user must reject a request
        with no bearer token, same as every other route on this router."""
        response = self.client.get("/admin/papers/auto-import/sources")
        self.assertIn(response.status_code, (401, 403))


class StartAutoImportTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(app.dependency_overrides.clear)
        app.dependency_overrides[get_super_admin_user] = lambda: _fake_super_admin()

    def test_400_when_exam_does_not_exist(self):
        db = AsyncMock()
        db.get = AsyncMock(return_value=None)
        app.dependency_overrides[get_db] = lambda: db

        response = self.client.post("/admin/papers/auto-import", json={"exam_id": 999, "year": 2024})
        self.assertEqual(response.status_code, 400)

    def test_422_when_resolver_raises_auto_import_error(self):
        db = AsyncMock()
        db.get = AsyncMock(return_value=_fake_exam())
        app.dependency_overrides[get_db] = lambda: db

        with patch(
            "app.routers.paper_ingestion.resolve_and_register",
            AsyncMock(side_effect=AutoImportError("no adapter configured")),
        ):
            response = self.client.post("/admin/papers/auto-import", json={"exam_id": 9, "year": 2024})
        self.assertEqual(response.status_code, 422)

    def test_404_when_nothing_found_for_that_year(self):
        db = AsyncMock()
        db.get = AsyncMock(return_value=_fake_exam())
        app.dependency_overrides[get_db] = lambda: db

        with patch("app.routers.paper_ingestion.resolve_and_register", AsyncMock(return_value=[])):
            response = self.client.post("/admin/papers/auto-import", json={"exam_id": 9, "year": 2099})
        self.assertEqual(response.status_code, 404)

    def test_happy_path_returns_registered_papers_and_schedules_background_jobs(self):
        db = AsyncMock()
        db.get = AsyncMock(return_value=_fake_exam())
        app.dependency_overrides[get_db] = lambda: db

        papers = [_fake_registered_paper(id=101), _fake_registered_paper(id=102, shift="Paper 2")]

        with patch(
            "app.routers.paper_ingestion.resolve_and_register", AsyncMock(return_value=papers)
        ), patch(
            "app.routers.paper_ingestion.run_auto_import_job", AsyncMock()
        ) as mock_run_job:
            response = self.client.post("/admin/papers/auto-import", json={"exam_id": 9, "year": 2024})

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["exam_id"], 9)
        self.assertEqual(body["year"], 2024)
        self.assertEqual(len(body["papers"]), 2)
        # A background fetch+parse job is scheduled for each still-
        # "discovered" paper -- never blocking this response on it.
        self.assertEqual(mock_run_job.call_count, 2)
        # Never leaks a correct answer/option anywhere in the response.
        self.assertNotIn("correct_option", str(body))

    def test_does_not_reschedule_a_paper_that_is_already_past_discovered(self):
        """Reusing an already-imported paper (see resolve_and_register's
        dedup) must not silently re-run fetch+parse on it and clobber
        whatever review state it's already in."""
        db = AsyncMock()
        db.get = AsyncMock(return_value=_fake_exam())
        app.dependency_overrides[get_db] = lambda: db

        already_parsed = _fake_registered_paper(id=101, status="parsed")

        with patch(
            "app.routers.paper_ingestion.resolve_and_register", AsyncMock(return_value=[already_parsed])
        ), patch(
            "app.routers.paper_ingestion.run_auto_import_job", AsyncMock()
        ) as mock_run_job:
            response = self.client.post("/admin/papers/auto-import", json={"exam_id": 9, "year": 2024})

        self.assertEqual(response.status_code, 201)
        mock_run_job.assert_not_called()


if __name__ == "__main__":
    unittest.main()
