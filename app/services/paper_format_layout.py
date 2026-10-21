"""Glue between an org's stored PaperFormat and a generated batch.

    generate  -> snapshot_format()   copies the template's layout + the values
                                     typed for THIS paper (course code, date,
                                     COs...) into AIQuestionBatch.paper_layout
    export    -> build_format_spec() turns that snapshot back into the
                                     FormatSpec the PDF / Word renderers use

Pure functions, no database access.
"""
from __future__ import annotations

import string
from typing import Any, Dict, List, Optional

from app.services.paper_export import FormatSpec, _fmt_marks


def default_prefix(index: int) -> str:
    """0 -> 'A', 1 -> 'B' ... used when a section has no label_prefix."""
    return string.ascii_uppercase[index % 26]


def question_labels(prefix: str, count: int) -> List[str]:
    return [f"{prefix}{i}" for i in range(1, count + 1)]


def spread_cos(co_codes: List[str], count: int, either_or: bool) -> List[str]:
    """CO for each of `count` questions, round-robin over the chosen COs.
    In an either/or part the two alternatives share a CO (that is how
    college papers print them: B1 (OR) B2 test the same outcome)."""
    if not co_codes:
        return [""] * count
    if either_or:
        return [co_codes[(i // 2) % len(co_codes)] for i in range(count)]
    return [co_codes[i % len(co_codes)] for i in range(count)]


def spread_k_levels(k_levels: List[str], count: int, either_or: bool) -> List[str]:
    """K-level (Bloom's/Knowledge level, e.g. "K2") for each of `count`
    questions -- same round-robin/either-or-pairs-share-one rule as
    spread_cos above, just for Question.k_level instead of co_code."""
    return spread_cos(k_levels, count, either_or)


def part_title(name: str, choice: str, count: int, marks: float) -> str:
    """'Part B' -> 'Part B (2 x 13 = 26 Marks)' unless the name already has a
    bracket (the template printed its own)."""
    if "(" in name or not count or not marks:
        return name
    n = count // 2 if choice == "either_or" else count
    n = max(n, 1)
    return f"{name} ({n} x {_fmt_marks(marks)} = {_fmt_marks(n * marks)} Marks)"


def snapshot_format(paper_format: Optional[Dict[str, Any]], header_values: Dict[str, str],
                    co_codes: List[str], co_descriptions: Dict[str, str],
                    k_levels: Optional[List[str]] = None,
                    course_id: Optional[int] = None, course_name: Optional[str] = None,
                    course_code: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not paper_format:
        return None
    snap = dict(paper_format)
    snap["header_values"] = dict(header_values or {})
    snap["co_codes"] = list(co_codes or [])
    snap["co_descriptions"] = dict(co_descriptions or {})
    snap["k_levels"] = list(k_levels or [])
    if course_id is not None:
        snap["course_id"] = course_id
    if course_name:
        snap["course_name"] = course_name
    if course_code:
        snap["course_code"] = course_code
    return snap


def build_format_spec(snapshot: Optional[Dict[str, Any]],
                      header_overrides: Optional[Dict[str, str]] = None) -> Optional[FormatSpec]:
    if not snapshot:
        return None
    values = dict(snapshot.get("header_values") or {})
    values.update({k: v for k, v in (header_overrides or {}).items() if v})
    return FormatSpec(
        institution=snapshot.get("institution"),
        department=snapshot.get("department"),
        test_title=snapshot.get("test_title"),
        header_rows=[list(r) for r in snapshot.get("header_rows") or []],
        header_values=values,
        answer_instruction=snapshot.get("answer_instruction"),
        show_marks_column=snapshot.get("show_marks_column", True),
        show_co_column=snapshot.get("show_co_column", False),
        show_k_column=snapshot.get("show_k_column", False),
        include_co_sheet=snapshot.get("include_co_sheet", False),
        bloom_levels=list(snapshot.get("bloom_levels") or []),
        footer_instructions=list(snapshot.get("footer_instructions") or []),
        co_codes=list(snapshot.get("co_codes") or []),
        co_descriptions=dict(snapshot.get("co_descriptions") or {}),
        k_levels=list(snapshot.get("k_levels") or []),
        course_name=snapshot.get("course_name"),
        course_code=snapshot.get("course_code"),
    )
