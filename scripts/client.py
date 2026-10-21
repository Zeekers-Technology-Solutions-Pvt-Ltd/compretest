import base64
import json
import time

import requests


TEST_SERIES_URL = "https://www.neetprep.com/graphql/TestSeriesRoute"
QUESTIONS_URL = "https://www.neetprep.com/graphql/QuestionsRoute"
TAGS_URL = "https://www.neetprep.com/graphql/GetQuestionTags"

COURSE_ID = "Q291cnNlOjg="

PAGE_SIZE = 10

# get_tests() pages independently of get_questions() (a different
# GraphQL connection with its own `first`) -- was previously hardcoded
# to the literal 15 in two places (the query's `first:15` and the
# `offset += 15` below it) that could silently drift out of sync.
TESTS_PAGE_SIZE = 15


class NeetPrepClient:

    def __init__(self):
        self.session = requests.Session()

        self.session.headers.update({
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": "https://www.neetprep.com",
            "Referer": "https://www.neetprep.com/",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/153.0.0.0 Safari/537.36"
            ),
        })

    # --------------------------------------------------------
    # GENERIC REQUEST
    # --------------------------------------------------------

    def post(self, url, query, variables=None):

        payload = {
            "query": query,
            "variables": variables or {},
        }

        for attempt in range(5):

            try:

                response = self.session.post(
                    url,
                    json=payload,
                    timeout=60,
                )

                # raise_for_status() below raises for any non-2xx; the
                # except clause splits 4xx (permanent -- never retried)
                # from everything else (network errors, 5xx -- retried).
                response.raise_for_status()

                data = response.json()

                if "errors" in data:

                    # A GraphQL-level error is also permanent (bad
                    # variables, unknown field, etc.) -- never worth
                    # retrying, unlike a network blip or a 5xx.
                    raise RuntimeError(
                        json.dumps(
                            data["errors"],
                            indent=2
                        )
                    )

                return data["data"]

            except requests.exceptions.HTTPError as exc:

                # 4xx (bad test id, auth failure, malformed query) is
                # permanent -- retrying wastes ~30s to reach the same
                # failure. 5xx is treated as transient below.
                status = exc.response.status_code if exc.response is not None else None
                if status is not None and 400 <= status < 500:
                    raise
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt)

            except RuntimeError:

                # GraphQL-level error (bad variables, unknown field) --
                # also permanent, never retried.
                raise

            except Exception:

                # Transient errors only (timeouts, connection resets,
                # bad JSON).
                if attempt == 4:
                    raise

                time.sleep(2 ** attempt)

    # --------------------------------------------------------
    # RELAY ID
    # --------------------------------------------------------

    @staticmethod
    def decode_relay_id(relay_id):

        try:

            decoded = base64.b64decode(
                relay_id
            ).decode()

            if ":" in decoded:
                return decoded.split(":", 1)[1]

            return decoded

        except Exception:

            return relay_id

    # --------------------------------------------------------
    # TEST LIST
    # --------------------------------------------------------

    def get_tests(self):

        query_template = """
        query TestSeriesRoute($orderBy_0:[AllTestsConnectionOrderBy]!) {
          root {
            _allTestsX5YFc:allTests(
              first:TESTS_PAGE_SIZE,
              offset:OFFSET,
              testType:["fullLength"],
              testSource:["NEET","AIPMT"],
              orderBy:$orderBy_0
            ) {

              totalCount

              edges {
                node {
                  id
                  name
                  startedAt
                  canStart
                  free
                  sections
                  numQuestions
                  durationInMin
                  syllabus
                  exam
                  year
                  pdfURL

                  questions {
                    total
                  }
                }
              }

              pageInfo {
                hasNextPage
                hasPreviousPage
              }
            }
          }
        }
        """

        tests = []

        offset = 0

        while True:

            query = query_template.replace(
                "TESTS_PAGE_SIZE",
                str(TESTS_PAGE_SIZE)
            ).replace(
                "OFFSET",
                str(offset)
            )

            data = self.post(
                TEST_SERIES_URL,
                query,
                {
                    "orderBy_0": ["IDDESC"]
                }
            )

            connection = (
                data["root"]
                ["_allTestsX5YFc"]
            )

            for edge in connection["edges"]:

                node = edge["node"]

                tests.append({
                    "test_id": self.decode_relay_id(
                        node["id"]
                    ),
                    "relay_id": node["id"],
                    "name": node["name"],
                    "started_at": node["startedAt"],
                    "can_start": node["canStart"],
                    "free": node["free"],
                    "sections": node["sections"],
                    "num_questions": node["numQuestions"],
                    "duration_minutes": node["durationInMin"],
                    "syllabus": node["syllabus"],
                    "exam": node["exam"],
                    "year": node["year"],
                    "pdf_url": node["pdfURL"],
                    "total_questions": (
                        node["questions"]["total"]
                    ),
                })

            if not connection["pageInfo"]["hasNextPage"]:
                break

            offset += TESTS_PAGE_SIZE

        return tests

    # --------------------------------------------------------
    # QUESTIONS
    # --------------------------------------------------------

    def get_questions(
        self,
        test_id,
        expected_total=None,
    ):

        query_template = """
        query QuestionsRoute {
          root {

            allQuestions(
              courseId:"COURSE_ID",
              first:PAGE_SIZE,
              offset:OFFSET,
              strict:false,
              pastYear:false,
              questionType:[],
              masterclassType:[],
              questionSource:[],
              questionLevel:[],
              testId:"TEST_ID",
              bookmark:false,
              incorrect:false,
              ncert:false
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
                  correctOptionIndex

                  premium
                  ncert
                  explanation
                  paidAccess
                  explanationWithAudio
                  explanationWithoutAudio

                  questionDetails(last:1) {
                    edges {
                      node {
                        id
                        year
                        exam
                      }
                    }
                  }

                  topics(first:10) {
                    edges {
                      node {
                        id
                        name
                      }
                    }
                  }

                  subTopics(first:10) {
                    edges {
                      node {
                        id
                        name
                      }
                    }
                  }
                }
              }

              pageInfo {
                hasNextPage
                hasPreviousPage
              }
            }
          }
        }
        """

        questions = []

        offset = 0

        while True:

            query = query_template.replace(
                "COURSE_ID",
                COURSE_ID
            ).replace(
                "PAGE_SIZE",
                str(PAGE_SIZE)
            ).replace(
                "OFFSET",
                str(offset)
            ).replace(
                "TEST_ID",
                str(test_id)
            )

            data = self.post(
                QUESTIONS_URL,
                query
            )

            connection = (
                data["root"]
                ["allQuestions"]
            )

            if expected_total is None:
                expected_total = connection[
                    "totalCount"
                ]

            edges = connection["edges"]

            for edge in edges:

                node = edge["node"]

                question_id = self.decode_relay_id(
                    node["id"]
                )

                details = node.get(
                    "questionDetails"
                ) or {}

                detail_edges = details.get(
                    "edges",
                    []
                )

                detail = (
                    detail_edges[0]["node"]
                    if detail_edges
                    else {}
                )

                topics = []

                for edge_topic in (
                    node.get("topics", {})
                    .get("edges", [])
                ):

                    topic = edge_topic["node"]

                    topics.append({
                        "id": topic["id"],
                        "name": topic["name"],
                    })

                subtopics = []

                for edge_subtopic in (
                    node.get("subTopics", {})
                    .get("edges", [])
                ):

                    subtopic = edge_subtopic["node"]

                    subtopics.append({
                        "id": subtopic["id"],
                        "name": subtopic["name"],
                    })

                questions.append({

                    "question_id": question_id,

                    "relay_id": node["id"],

                    "question_number": node[
                        "questionNum"
                    ],

                    "question_title": node[
                        "questionTitle"
                    ],

                    "question_html": node[
                        "question"
                    ],

                    "options_raw": node[
                        "options"
                    ],

                    "explanation_text": node[
                        "explanationText"
                    ],

                    "correct_option_index": node[
                        "correctOptionIndex"
                    ],

                    "explanation_html": node[
                        "explanation"
                    ],

                    "premium": node["premium"],

                    "ncert": node["ncert"],

                    "paid_access": node[
                        "paidAccess"
                    ],

                    "explanation_with_audio": node[
                        "explanationWithAudio"
                    ],

                    "explanation_without_audio": node[
                        "explanationWithoutAudio"
                    ],

                    "year": detail.get("year"),

                    "exam": detail.get("exam"),

                    "topics": topics,

                    "subtopics": subtopics,
                })

            print(
                f"Fetched "
                f"{len(questions)}/{expected_total}"
            )

            if not connection[
                "pageInfo"
            ]["hasNextPage"]:
                break

            offset += PAGE_SIZE

        return questions

    # --------------------------------------------------------
    # TAGS
    # --------------------------------------------------------

    def get_tags(self, question_ids):

        if not question_ids:
            return {}

        query = """
        query GetQuestionTags($where:JSON!) {
          questionTags(
            where:$where
          ) {
            questionId

            tag {
              id
              tag
            }
          }
        }
        """

        # Keep requests reasonably sized
        batch_size = 100

        result = {}

        for start in range(
            0,
            len(question_ids),
            batch_size
        ):

            batch = question_ids[
                start:start + batch_size
            ]

            data = self.post(
                TAGS_URL,
                query,
                {
                    "where": {
                        "questionIds": batch
                    }
                }
            )

            records = data[
                "questionTags"
            ]

            for record in records:

                question_id = str(
                    record["questionId"]
                )

                tag = record.get("tag")

                if not tag:
                    continue

                result.setdefault(
                    question_id,
                    []
                ).append({
                    "id": tag["id"],
                    "tag": tag["tag"],
                })

        return result