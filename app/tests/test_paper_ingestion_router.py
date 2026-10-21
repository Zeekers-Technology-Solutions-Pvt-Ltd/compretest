"""API tests for POST /admin/papers/{id}/parse
(app/routers/paper_ingestion.py::parse_paper).

Same boundary-mocking convention as the rest of this project's tests
(tests/test_paper_extraction.py, tests/test_paper_persistence.py): no
live database or Gemini call. Here the boundary is the DB session itself
-- `get_db` is overridden with a mock AsyncSession, and
`persist_parsed_paper` (the already-tested service function -- see
tests/test_paper_persistence.py) is patched out so this file only
exercises the route's own logic: auth wiring, paper lookup/validation,
status-code mapping, and the response shape.

Covers:
    - happy path: fetched paper -> 200, response mirrors PersistResult
      (never leaking a correct_option/answer field)
    - 404 when the paper doesn't exist / isn't owned by this admin
    - 409 when the paper hasn't been fetched yet (no extracted_text_path)
    - 409 when the paper's status isn't parse-ready
    - 422 when the service itself raises PaperParserError
    - the route is actually gated by the project's existing admin auth
      (get_admin_user) -- an unauthenticated request is rejected before
      ever reaching the handler, without overriding that dependency
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.security import get_admin_user
from app.database import get_db
from app.main import app
from app.models.quiz import AIQuestionBatch
from app.services.paper_parser import PaperParserError
from app.services.paper_persistence import PersistResult


def _fake_admin(**overrides):
    defaults = dict(id=1, role="manager", organization_id=None, is_admin=True)
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _fake_paper(**overrides):
    defaults = dict(
        id=42,
        owner_id=1,
        organization_id=None,
        status="fetched",
        extracted_text_path="/tmp/exam_papers/2026-01-01/extracted_abc.txt",
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _mock_db_for_paper(paper):
    """A mock AsyncSession whose db.execute(...) resolves the way
    _get_owned_paper_or_404's scope_owned(select(...)) query would --
    scalar_one_or_none() returning `paper` (or None if not found)."""
    db = AsyncMock()
    db.execute = AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: paper))
    db.commit = AsyncMock()
    db.get = AsyncMock(return_value=None)
    return db


class ParsePaperEndpointTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(app.dependency_overrides.clear)

    def _authorize_as_admin(self, admin=None):
        app.dependency_overrides[get_admin_user] = lambda: (admin or _fake_admin())

    def test_happy_path_returns_summary_matching_persist_result(self):
        paper = _fake_paper()
        db = _mock_db_for_paper(paper)
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        fake_batch = SimpleNamespace(id=17, status="completed", error_message=None)
        db.get = AsyncMock(return_value=fake_batch)

        fake_result = PersistResult(
            batch_id=17,
            created_count=87,
            skipped_duplicate_count=0,
            total_extracted_count=90,
            needs_review_count=12,
            chunk_errors=[],
        )

        with patch(
            "app.routers.paper_ingestion.persist_parsed_paper",
            AsyncMock(return_value=fake_result),
        ) as mock_persist:
            response = self.client.post("/admin/papers/42/parse")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["paper_id"], 42)
        self.assertEqual(body["batch_id"], 17)
        self.assertEqual(body["status"], "completed")
        self.assertEqual(body["total_questions"], 90)
        self.assertEqual(body["created_questions"], 87)
        self.assertEqual(body["needs_review"], 12)
        self.assertEqual(body["duplicate_questions"], 0)
        self.assertEqual(body["chunk_errors"], [])
        # Never invents/leaks an asserted answer anywhere in the response.
        self.assertNotIn("correct_option", body)
        self.assertNotIn("answer", body)
        mock_persist.assert_awaited_once()
        db.commit.assert_awaited()

    def test_forwards_allowed_chapters_from_request_body(self):
        paper = _fake_paper()
        db = _mock_db_for_paper(paper)
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()
        db.get = AsyncMock(return_value=SimpleNamespace(id=5, status="completed", error_message=None))

        fake_result = PersistResult(
            batch_id=5, created_count=1, skipped_duplicate_count=0,
            total_extracted_count=1, needs_review_count=0, chunk_errors=[],
        )

        with patch(
            "app.routers.paper_ingestion.persist_parsed_paper",
            AsyncMock(return_value=fake_result),
        ) as mock_persist:
            response = self.client.post(
                "/admin/papers/42/parse",
                json={"allowed_chapters": ["Laws of Motion", "Thermodynamics"]},
            )

        self.assertEqual(response.status_code, 200)
        _, kwargs = mock_persist.call_args
        self.assertEqual(kwargs.get("allowed_chapters"), ["Laws of Motion", "Thermodynamics"])

    def test_missing_body_forwards_none_allowed_chapters(self):
        paper = _fake_paper()
        db = _mock_db_for_paper(paper)
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()
        db.get = AsyncMock(return_value=SimpleNamespace(id=5, status="completed", error_message=None))

        fake_result = PersistResult(
            batch_id=5, created_count=0, skipped_duplicate_count=0,
            total_extracted_count=0, needs_review_count=0, chunk_errors=[],
        )

        with patch(
            "app.routers.paper_ingestion.persist_parsed_paper",
            AsyncMock(return_value=fake_result),
        ) as mock_persist:
            response = self.client.post("/admin/papers/42/parse")

        self.assertEqual(response.status_code, 200)
        _, kwargs = mock_persist.call_args
        self.assertIsNone(kwargs.get("allowed_chapters"))

    def test_returns_404_when_paper_not_found_or_not_owned(self):
        db = _mock_db_for_paper(None)
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch("app.routers.paper_ingestion.persist_parsed_paper") as mock_persist:
            response = self.client.post("/admin/papers/999/parse")

        self.assertEqual(response.status_code, 404)
        mock_persist.assert_not_called()

    def test_returns_409_when_not_yet_fetched(self):
        paper = _fake_paper(status="discovered", extracted_text_path=None)
        db = _mock_db_for_paper(paper)
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch("app.routers.paper_ingestion.persist_parsed_paper") as mock_persist:
            response = self.client.post("/admin/papers/42/parse")

        self.assertEqual(response.status_code, 409)
        mock_persist.assert_not_called()

    def test_returns_409_when_status_not_parse_ready(self):
        """Edge case: extracted_text_path somehow set but status regressed
        (e.g. "failed") -- the explicit status guard must still block it,
        independent of the extracted_text_path check."""
        paper = _fake_paper(status="failed")
        db = _mock_db_for_paper(paper)
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch("app.routers.paper_ingestion.persist_parsed_paper") as mock_persist:
            response = self.client.post("/admin/papers/42/parse")

        self.assertEqual(response.status_code, 409)
        mock_persist.assert_not_called()

    def test_returns_422_when_service_raises_parser_error(self):
        paper = _fake_paper()
        db = _mock_db_for_paper(paper)
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch(
            "app.routers.paper_ingestion.persist_parsed_paper",
            AsyncMock(side_effect=PaperParserError("no chunks produced")),
        ):
            response = self.client.post("/admin/papers/42/parse")

        self.assertEqual(response.status_code, 422)
        db.commit.assert_not_awaited()

    def test_rejects_unauthenticated_request_without_overriding_auth(self):
        """No get_admin_user override here at all -- this exercises the
        real, existing auth dependency chain (get_admin_user ->
        get_current_user -> oauth2 bearer token), same as every other
        route in this router. A request with no token must never reach
        the handler."""
        db = _mock_db_for_paper(_fake_paper())
        app.dependency_overrides[get_db] = lambda: db

        with patch("app.routers.paper_ingestion.persist_parsed_paper") as mock_persist:
            response = self.client.post("/admin/papers/42/parse")

        self.assertEqual(response.status_code, 401)
        mock_persist.assert_not_called()


class ApplyAnswerKeyEndpointTests(unittest.TestCase):
    """POST /admin/papers/{id}/answer-key
    (app/routers/paper_ingestion.py::apply_answer_key).

    Same boundary as the parse tests above: the already-tested service
    (apply_answer_key_to_paper -- see
    app/tests/test_answer_key_matching.py) is patched out, so this only
    exercises the route's own logic -- auth, paper lookup, entry
    translation, response shape, and that it commits.
    """

    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(app.dependency_overrides.clear)

    def _authorize_as_admin(self, admin=None):
        app.dependency_overrides[get_admin_user] = lambda: (admin or _fake_admin())

    def test_happy_path_returns_match_summary(self):
        db = _mock_db_for_paper(_fake_paper())
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch(
            "app.routers.paper_ingestion.apply_answer_key_to_paper",
            AsyncMock(return_value={"matched": 40, "unmatched": 8, "total": 48}),
        ) as mock_apply:
            response = self.client.post(
                "/admin/papers/42/answer-key",
                json={"entries": [{"question_number": 1, "option": "B", "subject": "Physics"}]},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body, {"paper_id": 42, "matched": 40, "unmatched": 8, "total": 48})
        mock_apply.assert_awaited_once()
        db.commit.assert_awaited()

    def test_forwards_entries_as_service_dataclasses(self):
        """The route must hand the service real AnswerKeyEntry objects
        carrying subject through -- dropping subject here would silently
        reintroduce the cross-subject mismatch the scoping prevents."""
        db = _mock_db_for_paper(_fake_paper())
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch(
            "app.routers.paper_ingestion.apply_answer_key_to_paper",
            AsyncMock(return_value={"matched": 2, "unmatched": 0, "total": 2}),
        ) as mock_apply:
            response = self.client.post(
                "/admin/papers/42/answer-key",
                json={"entries": [
                    {"question_number": 1, "option": "B", "subject": "Physics"},
                    {"question_number": 1, "option": "C", "subject": "Chemistry"},
                ]},
            )

        self.assertEqual(response.status_code, 200)
        args, _ = mock_apply.call_args
        entries = list(args[2])
        self.assertEqual(len(entries), 2)
        self.assertEqual(
            [(e.subject, e.question_number, e.option) for e in entries],
            [("Physics", 1, "B"), ("Chemistry", 1, "C")],
        )

    def test_subject_is_optional_on_an_entry(self):
        db = _mock_db_for_paper(_fake_paper())
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch(
            "app.routers.paper_ingestion.apply_answer_key_to_paper",
            AsyncMock(return_value={"matched": 1, "unmatched": 0, "total": 1}),
        ) as mock_apply:
            response = self.client.post(
                "/admin/papers/42/answer-key",
                json={"entries": [{"question_number": 3, "option": "A"}]},
            )

        self.assertEqual(response.status_code, 200)
        args, _ = mock_apply.call_args
        self.assertIsNone(list(args[2])[0].subject)

    def test_returns_404_when_paper_not_found_or_not_owned(self):
        db = _mock_db_for_paper(None)
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch("app.routers.paper_ingestion.apply_answer_key_to_paper") as mock_apply:
            response = self.client.post(
                "/admin/papers/999/answer-key",
                json={"entries": [{"question_number": 1, "option": "A"}]},
            )

        self.assertEqual(response.status_code, 404)
        mock_apply.assert_not_called()

    def test_rejects_an_empty_key(self):
        db = _mock_db_for_paper(_fake_paper())
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch("app.routers.paper_ingestion.apply_answer_key_to_paper") as mock_apply:
            response = self.client.post("/admin/papers/42/answer-key", json={"entries": []})

        self.assertEqual(response.status_code, 422)
        mock_apply.assert_not_called()

    def test_rejects_a_zero_or_negative_question_number(self):
        """order_index 0 means "the parser couldn't tell" -- such a
        question can never be keyed, so an entry claiming that number is
        a transcription error, not a match."""
        db = _mock_db_for_paper(_fake_paper())
        app.dependency_overrides[get_db] = lambda: db
        self._authorize_as_admin()

        with patch("app.routers.paper_ingestion.apply_answer_key_to_paper") as mock_apply:
            response = self.client.post(
                "/admin/papers/42/answer-key",
                json={"entries": [{"question_number": 0, "option": "A"}]},
            )

        self.assertEqual(response.status_code, 422)
        mock_apply.assert_not_called()

    def test_rejects_unauthenticated_request_without_overriding_auth(self):
        db = _mock_db_for_paper(_fake_paper())
        app.dependency_overrides[get_db] = lambda: db

        with patch("app.routers.paper_ingestion.apply_answer_key_to_paper") as mock_apply:
            response = self.client.post(
                "/admin/papers/42/answer-key",
                json={"entries": [{"question_number": 1, "option": "A"}]},
            )

        self.assertEqual(response.status_code, 401)
        mock_apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()
