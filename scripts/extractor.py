import json
from datetime import datetime, timezone
from pathlib import Path

try:
    # Works when run as `python -m scripts.extractor` (package context).
    from .client import NeetPrepClient
except ImportError:
    # Works when run directly as `python scripts/extractor.py` or
    # imported from a sibling script in this same directory -- there is
    # no scripts/__init__.py, so the relative import above fails outside
    # a `-m` invocation.
    from client import NeetPrepClient


DATA_DIR = Path("app/data/neetprep")

TEST_DIR = DATA_DIR / "tests"

QUESTION_DIR = DATA_DIR / "questions"


def extract_test(test_id: str, *, client: NeetPrepClient = None, test: dict = None):
    """Extracts one test. Pass `client` and/or `test` (already-fetched
    test-list metadata for this test_id) when calling this in a loop over
    many tests -- see extract_all_tests() below -- so the full paginated
    test list isn't re-fetched from NEETprep on every single call.
    """

    if client is None:
        client = NeetPrepClient()

    print("=" * 70)
    print("NEETPREP TEST EXTRACTION")
    print("=" * 70)

    print(f"Test ID: {test_id}")

    # --------------------------------------------------------
    # 1. GET TEST METADATA
    # --------------------------------------------------------

    if test is None:

        print("\nFetching test metadata...")

        tests = client.get_tests()

        test = next(
            (
                item
                for item in tests
                if str(item["test_id"]) == str(test_id)
            ),
            None,
        )

    if not test:

        raise ValueError(
            f"Test ID {test_id} not found"
        )

    print(
        f"Test: {test['name']}"
    )

    print(
        f"Expected questions: "
        f"{test['total_questions']}"
    )

    print(
        f"Duration: "
        f"{test['duration_minutes']} minutes"
    )

    print(
        f"Exam: {test['exam']}"
    )

    print(
        f"Subjects: "
        f"{test['sections']}"
    )

    # --------------------------------------------------------
    # 2. GET QUESTIONS
    # --------------------------------------------------------

    print("\nFetching questions...")

    questions = client.get_questions(
        test_id=test_id,
        expected_total=test[
            "total_questions"
        ],
    )

    print(
        f"\nFetched {len(questions)} questions"
    )

    # --------------------------------------------------------
    # 3. GET TAGS
    # --------------------------------------------------------

    print("\nFetching tags...")

    question_ids = [
        int(q["question_id"])
        for q in questions
        if str(q["question_id"]).isdigit()
    ]

    tags = client.get_tags(
        question_ids
    )

    print(
        f"Tags fetched for "
        f"{len(tags)} questions"
    )

    # Attach tags
    for question in questions:

        question["tags"] = tags.get(
            str(question["question_id"]),
            []
        )

    # --------------------------------------------------------
    # 4. COMPLETE DATASET
    # --------------------------------------------------------

    dataset = {

        "source": "neetprep",

        "extracted_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "test": test,

        "question_count": len(
            questions
        ),

        "questions": questions,
    }

    # --------------------------------------------------------
    # 5. SAVE
    # --------------------------------------------------------

    TEST_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    QUESTION_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    output_file = (
        TEST_DIR /
        f"{test_id}.json"
    )

    with open(
        output_file,
        "w",
        encoding="utf-8"
    ) as fh:

        json.dump(
            dataset,
            fh,
            indent=2,
            ensure_ascii=False
        )

    print(
        f"\nSaved: {output_file}"
    )

    print("=" * 70)

    return dataset


def extract_all_tests(*, skip_existing: bool = True):
    """Fetches the test list ONCE, then extracts every test with it --
    the efficient version of:

        tests = client.get_tests()
        for test in tests:
            extract_test(test["test_id"])

    which looks correct but makes extract_test() re-fetch the ENTIRE
    paginated test list again on every iteration (N+1 full fetches for N
    tests instead of 1) since it ignores the caller's already-fetched
    `tests` and ignores `client` entirely -- a fresh NeetPrepClient() per
    call too.

    skip_existing=True (default) skips any test_id whose JSON file
    already exists under TEST_DIR, so an interrupted run can just be
    re-run to pick up where it left off. A single test failing (network
    error, malformed data) is caught, logged, and does NOT stop the rest
    of the run -- same "one bad item never aborts the whole batch"
    principle as app/services/paper_persistence.py's chunk_errors.
    """
    client = NeetPrepClient()

    print("Fetching full test list...")
    tests = client.get_tests()
    print(f"Found {len(tests)} tests\n")

    results = {"extracted": [], "skipped": [], "failed": []}

    for index, test in enumerate(tests, start=1):

        test_id = test["test_id"]
        output_file = TEST_DIR / f"{test_id}.json"

        print(f"[{index}/{len(tests)}] test_id={test_id} -- {test['name']}")

        if skip_existing and output_file.exists():
            print("  already saved, skipping\n")
            results["skipped"].append(test_id)
            continue

        try:
            extract_test(test_id, client=client, test=test)
            results["extracted"].append(test_id)
        except Exception as exc:
            print(f"  FAILED: {exc}\n")
            results["failed"].append((test_id, str(exc)))

    print("=" * 70)
    print("BULK EXTRACTION SUMMARY")
    print("=" * 70)
    print(f"Extracted: {len(results['extracted'])}")
    print(f"Skipped (already saved): {len(results['skipped'])}")
    print(f"Failed: {len(results['failed'])}")
    for test_id, error in results["failed"]:
        print(f"  - {test_id}: {error}")

    return results


if __name__ == "__main__":

    import sys

    if "--all" in sys.argv:
        extract_all_tests()
    else:
        # TEST ONLY
        extract_test("5057704")