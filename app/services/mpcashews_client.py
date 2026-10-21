"""Async client for pulling questions out of the mpcashews quiz server's
GraphQL API (your own other server -- see app/services/mpcashews_import.py
for how these get written into this app's own Question bank).

This is a straight async/httpx port of the original one-off script's
GraphQL query + HTML-cleanup logic (same query shape, same
clean_html/extract_images/parse_options behaviour), wired into this
project's own conventions (httpx.AsyncClient, logging, env-configured
endpoint) instead of a standalone requests script with hardcoded
constants.

Configuration (see .env.example):
    MPCASHEWS_GRAPHQL_URL   -- defaults to https://www.neetpre.com/graphql/QuestionsRoute
    MPCASHEWS_TAGS_URL      -- defaults to https://www.neetprep.com/graphql/GetQuestionTags
    MPCASHEWS_COURSE_ID     -- Relay-encoded Course id, e.g. "Q291cnNlOjg="
"""
from __future__ import annotations

import base64
import html
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

GRAPHQL_URL = os.getenv("MPCASHEWS_GRAPHQL_URL", "https://www.neetprep.com/graphql/QuestionsRoute")
TAGS_URL = os.getenv("MPCASHEWS_TAGS_URL", "https://www.neetprep.com/graphql/GetQuestionTags")
DEFAULT_COURSE_ID = os.getenv("MPCASHEWS_COURSE_ID", "")

PAGE_SIZE = 10


class MpcashewsClientError(RuntimeError):
    """Raised when mpcashews' own GraphQL API couldn't be reached at all,
    or returned a GraphQL-level error -- never raised for "this test has
    no more questions" (that's just an empty page, a normal outcome)."""


@dataclass
class MpcashewsQuestion:
    """One question as fetched + cleaned from mpcashews, before it's
    mapped onto this app's own Question model (see
    build_question_kwargs() in mpcashews_import.py)."""

    external_id: str  # numeric id decoded from the Relay id, as a string
    question_num: Optional[int]
    question_text: str
    image_urls: List[str]
    options: List[str]
    correct_option_index: Optional[int]
    explanation: str
    year: Optional[int]
    exam: Optional[str]
    topics: List[str]
    subtopics: List[str]
    tags: List[str] = field(default_factory=list)
    premium: bool = False


_QUESTIONS_QUERY = """
query QuestionsRoute {
  root {
    allQuestions(
      courseId: "%(course_id)s"
      first: %(first)s
      offset: %(offset)s
      strict: false
      pastYear: false
      questionType: []
      masterclassType: []
      questionSource: []
      questionLevel: []
      testId: "%(test_id)s"
      bookmark: false
      incorrect: false
      ncert: false
    ) {
      totalCount
      edges {
        node {
          id
          questionNum
          questionTitle
          question
          options
          explanationText
          explanation
          correctOptionIndex
          premium
          ncert
          paidAccess
          _questionDetails3wxeRf: questionDetails(last: 1) {
            edges { node { id year exam } }
          }
          _topics3kIoNJ: topics(first: 10) {
            edges { node { id name } }
          }
          _subTopics1oRyyE: subTopics(first: 10) {
            edges { node { id name } }
          }
        }
      }
      pageInfo { hasNextPage hasPreviousPage }
    }
  }
}
"""

_TAGS_QUERY = """
query GetQuestionTags($where: JSON!) {
  questionTags(where: $where) {
    questionId
    tag { id tag }
  }
}
"""


def _clean_html(value: Optional[str]) -> str:
    if not value:
        return ""
    value = html.unescape(value)
    soup = BeautifulSoup(value, "html.parser")
    for img in soup.find_all("img"):
        src = img.get("src")
        if src:
            img.replace_with(f"\n[IMAGE: {src}]\n")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def _extract_images(value: Optional[str]) -> List[str]:
    if not value:
        return []
    soup = BeautifulSoup(html.unescape(value), "html.parser")
    return [img.get("src") for img in soup.find_all("img") if img.get("src")]


def _parse_options(raw_options: Any) -> List[str]:
    """Flattened to plain option text only -- this app's Question.options
    column is a plain list[str] (see validate_multiple_choice in
    app/services/question_types.py), unlike the original script's
    {"label", "text"} dicts."""
    if not raw_options:
        return []
    if isinstance(raw_options, str):
        import json
        try:
            parsed = json.loads(raw_options)
            raw_options = list(parsed.values()) if isinstance(parsed, dict) else parsed
        except Exception:
            return []
    if not isinstance(raw_options, list):
        return []
    result = []
    for opt in raw_options:
        if isinstance(opt, dict):
            text = opt.get("text") or opt.get("option") or opt.get("value") or ""
        else:
            text = str(opt)
        result.append(_clean_html(text))
    return result


def _decode_relay_numeric_id(encoded_id: str) -> Optional[str]:
    """"UXVlc3Rpb246NTk4MjEz" -> "Question:598213" -> "598213"."""
    try:
        decoded = base64.b64decode(encoded_id).decode("utf-8")
        if ":" in decoded:
            return decoded.split(":")[-1]
    except Exception:
        return None
    return None


def _parse_node(node: Dict[str, Any]) -> MpcashewsQuestion:
    encoded_id = node.get("id") or ""
    numeric_id = _decode_relay_numeric_id(encoded_id) or encoded_id

    detail_edges = (node.get("_questionDetails3wxeRf") or {}).get("edges") or []
    year = exam = None
    if detail_edges:
        detail_node = detail_edges[0].get("node") or {}
        year = detail_node.get("year")
        exam = detail_node.get("exam")

    topics = [
        edge["node"]["name"]
        for edge in (node.get("_topics3kIoNJ") or {}).get("edges") or []
        if edge.get("node", {}).get("name")
    ]
    subtopics = [
        edge["node"]["name"]
        for edge in (node.get("_subTopics1oRyyE") or {}).get("edges") or []
        if edge.get("node", {}).get("name")
    ]

    question_html = node.get("question") or node.get("questionTitle") or ""
    explanation_html = node.get("explanation") or node.get("explanationText") or ""

    return MpcashewsQuestion(
        external_id=str(numeric_id),
        question_num=node.get("questionNum"),
        question_text=_clean_html(question_html),
        image_urls=_extract_images(question_html),
        options=_parse_options(node.get("options")),
        correct_option_index=node.get("correctOptionIndex"),
        explanation=_clean_html(explanation_html),
        year=int(year) if isinstance(year, (int, str)) and str(year).isdigit() else None,
        exam=exam,
        topics=topics,
        subtopics=subtopics,
        premium=bool(node.get("premium")),
    )


class MpcashewsClient:
    """One import run's worth of calls against mpcashews. Use as an
    async context manager so the underlying connection pool is always
    closed, same convention as ExamSourceAdapter._confirm_pdf_url's
    httpx.AsyncClient usage in app/services/exam_sources/base.py."""

    def __init__(self, course_id: Optional[str] = None, timeout: float = 30.0):
        self.course_id = course_id or DEFAULT_COURSE_ID
        self._client = httpx.AsyncClient(
            timeout=timeout,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Origin": "https://www.neetprep.com",
                "Referer": "https://www.neetprep.com/",
                "User-Agent": "Mozilla/5.0 (compatible; ClassMarkerImportBot/1.0)",
            },
        )

    async def __aenter__(self) -> "MpcashewsClient":
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self._client.aclose()

    async def _post(self, url: str, payload: dict) -> dict:
        try:
            resp = await self._client.post(url, json=payload)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise MpcashewsClientError(f"Could not reach {url}: {exc}") from exc

        data = resp.json()
        if "errors" in data:
            raise MpcashewsClientError(f"mpcashews GraphQL error: {data['errors']}")
        return data["data"]

    async def fetch_test_questions(self, test_id: str) -> List[MpcashewsQuestion]:
        """Every question in this test, across all pages, in one list."""
        all_questions: List[MpcashewsQuestion] = []
        offset = 0
        total_count: Optional[int] = None

        while True:
            query = _QUESTIONS_QUERY % {
                "course_id": self.course_id,
                "first": PAGE_SIZE,
                "offset": offset,
                "test_id": test_id,
            }
            data = await self._post(GRAPHQL_URL, {"query": query})
            page = data["root"]["allQuestions"]

            if total_count is None:
                total_count = page.get("totalCount", 0)
                logger.info("mpcashews test %s: %d questions total", test_id, total_count)

            edges = page.get("edges", [])
            if not edges:
                break

            for edge in edges:
                node = edge.get("node")
                if node:
                    all_questions.append(_parse_node(node))

            if not page.get("pageInfo", {}).get("hasNextPage"):
                break
            offset += PAGE_SIZE

        tags_by_id = await self.fetch_tags([q.external_id for q in all_questions])
        for q in all_questions:
            q.tags = [t["tag"] for t in tags_by_id.get(q.external_id, []) if t.get("tag")]

        return all_questions

    async def fetch_tags(self, numeric_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        if not numeric_ids:
            return {}
        int_ids = []
        for i in numeric_ids:
            try:
                int_ids.append(int(i))
            except (TypeError, ValueError):
                continue
        if not int_ids:
            return {}

        tags_by_question: Dict[str, List[Dict[str, Any]]] = {}
        batch_size = 100
        for start in range(0, len(int_ids), batch_size):
            batch = int_ids[start:start + batch_size]
            payload = {
                "operationName": "GetQuestionTags",
                "query": _TAGS_QUERY,
                "variables": {"where": {"questionIds": batch}},
            }
            try:
                data = await self._post(TAGS_URL, payload)
            except MpcashewsClientError as exc:
                # Tags are enrichment, not core content -- a tag-fetch
                # failure should never abort the whole question import.
                logger.warning("mpcashews tag fetch failed for batch starting %s: %s", start, exc)
                continue

            for row in data.get("questionTags", []):
                qid = str(row.get("questionId"))
                tag = row.get("tag")
                if not tag:
                    continue
                tags_by_question.setdefault(qid, []).append(tag)

        return tags_by_question

    async def search_tests(self, query: str, limit: int = 20) -> List[Dict[str, str]]:
        """Best-effort search for a test by name.

        mpcashews has no confirmed dedicated "list/search tests" query --
        nobody's captured the real request from mpcashews.in's own browse
        UI yet. What we do know for certain is that a "test" IS a Tag
        (see fetch_tags: a question's mpcashews tags include entries like
        {"tag": "Test 1 2026 (ReTest)"}, and that tag's decoded numeric
        id is exactly what QuestionsRoute's testId argument expects).

        So this reuses the same questionTags(where: JSON!) endpoint
        fetch_tags() already calls, but swaps the `questionIds` filter
        for a `tag_Icontains` filter -- a guess based on the Django/
        Graphene-style naming fetch_tags' own `questionIds` filter key
        already implies. If mpcashews' schema doesn't actually support
        that filter key, this raises MpcashewsClientError same as any
        other bad GraphQL call, which the router surfaces as a normal
        400 -- it never touches or breaks the by-ID preview/import flow,
        which stays the reliable path regardless of whether this guess
        pans out.

        Once you capture the real query from mpcashews.in's own network
        tab, swap this method's payload for that query -- the return
        shape (list of {"test_id", "name"}, deduped) is what the router
        and frontend already expect, so nothing else needs to change.
        """
        if not query or not query.strip():
            return []

        payload = {
            "operationName": "GetQuestionTags",
            "query": _TAGS_QUERY,
            "variables": {"where": {"tag_Icontains": query.strip()}},
        }
        data = await self._post(TAGS_URL, payload)

        seen: Dict[str, Dict[str, str]] = {}
        for row in data.get("questionTags", []):
            tag = row.get("tag") or {}
            encoded_id = tag.get("id")
            name = tag.get("tag")
            if not encoded_id or not name:
                continue
            numeric_id = _decode_relay_numeric_id(encoded_id)
            if not numeric_id or numeric_id in seen:
                continue
            seen[numeric_id] = {"test_id": numeric_id, "name": name}
            if len(seen) >= limit:
                break

        return list(seen.values())
