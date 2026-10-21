"""Extract a NEETprep test and store it as a Quiz + Questions in this
app's own database -- the missing "store" step: scripts/client.py and
scripts/extractor.py only fetch and save JSON to disk, they never write
to the DB. This script bridges that gap using
app/services/neetprep_import.py.

Usage:
    python -m scripts.store_neetprep_test TEST_ID
    python -m scripts.store_neetprep_test TEST_ID --file app/data/neetprep/tests/TEST_ID.json

If --file is omitted and no saved JSON is found for TEST_ID under
app/data/neetprep/tests/, this fetches it fresh via extractor.extract_test()
first (same as running scripts/extractor.py directly), then imports it.

owner_id: every Question/Quiz row needs one (same requirement
mpcashews_import.py has). Resolved automatically to the first
is_admin=True user found -- pass --owner-id to override.
"""
import argparse
import asyncio
import json
import selectors
from pathlib import Path

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.user import User
from app.services.neetprep_import import NeetPrepImportError, import_test

try:
    from .extractor import extract_test, TEST_DIR
except ImportError:
    from extractor import extract_test, TEST_DIR


async def _resolve_owner_id(db, explicit_owner_id: int | None) -> int | None:
    if explicit_owner_id is not None:
        return explicit_owner_id
    result = await db.execute(select(User.id).where(User.is_admin.is_(True)).limit(1))
    owner_id = result.scalar_one_or_none()
    if owner_id is None:
        print("WARNING: no admin user found -- questions/quiz will be created with owner_id=NULL")
    return owner_id


async def store_test(test_id: str, *, dataset_path: Path | None, owner_id: int | None) -> None:
    if dataset_path is not None:
        with open(dataset_path, "r", encoding="utf-8") as fh:
            dataset = json.load(fh)
    else:
        saved_path = TEST_DIR / f"{test_id}.json"
        if saved_path.exists():
            print(f"Using previously saved dataset: {saved_path}")
            with open(saved_path, "r", encoding="utf-8") as fh:
                dataset = json.load(fh)
        else:
            print(f"No saved dataset found for test {test_id} -- fetching from NEETprep...")
            dataset = extract_test(test_id)

    async with AsyncSessionLocal() as db:
        try:
            resolved_owner_id = await _resolve_owner_id(db, owner_id)
            summary = await import_test(db, dataset, owner_id=resolved_owner_id)
        except NeetPrepImportError as exc:
            print(f"IMPORT FAILED: {exc}")
            raise

    print()
    print("=" * 50)
    print("NEETPREP STORE COMPLETED")
    print("=" * 50)
    print(f"Test ID: {summary.test_id}")
    print(f"Quiz ID: {summary.quiz_id}")
    print(f"Questions fetched: {summary.total_fetched}")
    print(f"Created: {summary.created}  |  Updated: {summary.updated}")
    print(f"Linked to quiz (gradable): {summary.linked}")
    print(f"Left as unlinked drafts (no verified answer): {summary.left_as_draft}")
    print(f"Skipped (malformed): {summary.skipped}")
    if summary.errors:
        print("\nErrors:")
        for err in summary.errors:
            print(f"  - {err}")


async def store_all_tests(*, owner_id: int | None) -> None:
    """Imports every already-extracted test under TEST_DIR in one run --
    the store-side counterpart to extractor.extract_all_tests(). Reuses
    one DB session/resolved owner_id across every test (rather than
    reopening a session per test) and, matching extract_all_tests()'s
    own principle, never lets one bad dataset abort the rest of the run.
    """
    dataset_files = sorted(TEST_DIR.glob("*.json"))
    if not dataset_files:
        print(f"No saved datasets found under {TEST_DIR} -- run `python -m scripts.extractor --all` first.")
        return

    print(f"Found {len(dataset_files)} saved test(s) to import\n")

    totals = {"created": 0, "updated": 0, "linked": 0, "left_as_draft": 0, "skipped": 0}
    failed: list[tuple[str, str]] = []

    async with AsyncSessionLocal() as db:
        resolved_owner_id = await _resolve_owner_id(db, owner_id)

        for index, path in enumerate(dataset_files, start=1):
            with open(path, "r", encoding="utf-8") as fh:
                dataset = json.load(fh)

            test_id = dataset.get("test", {}).get("test_id", path.stem)
            print(f"[{index}/{len(dataset_files)}] {path.name} (test_id={test_id})")

            try:
                summary = await import_test(db, dataset, owner_id=resolved_owner_id)
            except NeetPrepImportError as exc:
                print(f"  FAILED: {exc}\n")
                failed.append((str(test_id), str(exc)))
                continue

            print(
                f"  quiz={summary.quiz_id} created={summary.created} "
                f"updated={summary.updated} linked={summary.linked} "
                f"draft={summary.left_as_draft} skipped={summary.skipped}\n"
            )
            totals["created"] += summary.created
            totals["updated"] += summary.updated
            totals["linked"] += summary.linked
            totals["left_as_draft"] += summary.left_as_draft
            totals["skipped"] += summary.skipped

    print("=" * 50)
    print("NEETPREP BULK STORE COMPLETED")
    print("=" * 50)
    print(f"Tests processed: {len(dataset_files) - len(failed)}/{len(dataset_files)}")
    print(f"Questions created: {totals['created']}  |  updated: {totals['updated']}")
    print(f"Linked to quizzes (gradable): {totals['linked']}")
    print(f"Left as unlinked drafts: {totals['left_as_draft']}")
    print(f"Skipped (malformed): {totals['skipped']}")
    if failed:
        print(f"\nFailed tests ({len(failed)}):")
        for test_id, error in failed:
            print(f"  - {test_id}: {error}")


def main():
    parser = argparse.ArgumentParser(description="Extract + store NEETprep test(s) as Quiz/Question rows.")
    parser.add_argument("test_id", nargs="?", default=None, help="NEETprep numeric test id (omit when using --all)")
    parser.add_argument("--all", action="store_true", help="Import every already-extracted test under app/data/neetprep/tests/")
    parser.add_argument("--file", type=Path, default=None, help="Use an already-saved dataset JSON instead of fetching/looking one up")
    parser.add_argument("--owner-id", type=int, default=None, help="Override the auto-resolved admin owner_id")
    args = parser.parse_args()

    if args.all:
        if args.test_id or args.file:
            parser.error("--all cannot be combined with a test_id or --file")
        asyncio.run(
            store_all_tests(owner_id=args.owner_id),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
        return

    if not args.test_id:
        parser.error("test_id is required unless --all is given")

    asyncio.run(
        store_test(args.test_id, dataset_path=args.file, owner_id=args.owner_id),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )


if __name__ == "__main__":
    main()
